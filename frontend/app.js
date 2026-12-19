const $ = (id) => document.getElementById(id);
const nowTime = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
let patients = [];
let audit = [];
let currentUser = null;
let csrfToken = "";
let photoPreviewUrl;
let modalReturnFocus = null;
let chartRange = 7;

const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const PHOTO_TYPES = ["image/jpeg", "image/png"];
const priorityOrder = { P1: 1, P2: 2, P3: 3, P4: 4, P5: 5 };
const priorityLabels = {
  P1: "Immediate",
  P2: "Very urgent",
  P3: "Urgent",
  P4: "Less urgent",
  P5: "Routine",
};
const priorityGroups = [
  { label: "Critical", levels: ["P1"], filter: "P1", tone: "critical" },
  { label: "High", levels: ["P2"], filter: "P2", tone: "high" },
  { label: "Medium", levels: ["P3"], filter: "P3", tone: "medium" },
  { label: "Low", levels: ["P4", "P5"], filter: "P4,P5", tone: "low" },
];

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function initials(name) {
  return String(name || "Unknown")
    .trim()
    .split(/\s+/)
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
}

function priorityLabel(priority) {
  return priorityLabels[priority] || "Unassigned";
}

function priorityBadge(priority) {
  const knownPriority = Boolean(priorityLabels[priority]);
  const label = knownPriority ? `${priority} · ${priorityLabel(priority)}` : "No saved suggestion";
  const className = knownPriority ? String(priority).toLowerCase() : "unassigned";
  return `<span class="priority ${className}">${escapeHTML(label)}</span>`;
}

function sortedPatients() {
  return [...patients].sort((a, b) => (
    (priorityOrder[a.priority] || 6) - (priorityOrder[b.priority] || 6)
  ));
}

function canWrite() {
  return currentUser && currentUser.role !== "doctor";
}

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  const method = (options.method || "GET").toUpperCase();
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && csrfToken) {
    headers.set("X-CSRF-Token", csrfToken);
  }
  const response = await fetch(url, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  if (response.status === 401) {
    window.location.replace("/login");
  }
  return response;
}

function patientAvatar(patient) {
  const avatar = patient.hasPhoto
    ? `<img src="/api/patients/${encodeURIComponent(patient.id)}/photo" alt="" loading="lazy">`
    : escapeHTML(initials(patient.name));
  if (!canWrite()) {
    return `<span class="patient-initial" aria-hidden="true">${avatar}</span>`;
  }
  const action = patient.hasPhoto ? "Change" : "Upload";
  return `<button type="button" class="patient-initial photo-button" data-photo-upload="${escapeHTML(patient.id)}" title="${action} patient photo" aria-label="${action} profile photo for ${escapeHTML(patient.name)}">${avatar}</button>`;
}

function patientCell(patient) {
  return `<div class="patient-cell">${patientAvatar(patient)}<div class="patient-meta"><button type="button" class="patient-name" data-patient-profile="${escapeHTML(patient.id)}">${escapeHTML(patient.name)}</button><small>${escapeHTML(patient.id)} · ${escapeHTML(patient.age)} yrs</small></div></div>`;
}

function statusClass(status) {
  const normalized = String(status || "Pending review").toLowerCase().replace(/\s+/g, "-");
  return normalized === "pending-review" ? "pending" : normalized;
}

function relativeTime(value) {
  if (!value) return "Not assessed";
  const timestamp = new Date(value).getTime();
  if (!Number.isFinite(timestamp)) return "Time unavailable";
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "Yesterday" : `${days} days ago`;
}

function formatAuditTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function renderStats() {
  const pending = patients.filter((patient) => patient.status === "Pending review").length;
  const critical = patients.filter((patient) => patient.priority === "P1").length;
  const immediatePending = patients.filter((patient) => (
    patient.priority === "P1" && patient.status === "Pending review"
  )).length;
  const suggestions = patients.filter((patient) => priorityLabels[patient.priority]).length;
  $("statQueue").textContent = String(patients.length);
  $("statImmediate").textContent = String(critical);
  $("statReview").textContent = String(pending);
  $("statAudit").textContent = String(audit.length);
  $("aiSavedSuggestions").textContent = String(suggestions);
  $("criticalCount").textContent = String(immediatePending);
  $("navQueueCount").textContent = String(patients.length);
  $("queueTotal").textContent = String(patients.length);

  const banner = $("criticalBanner");
  banner.classList.toggle("is-clear", immediatePending === 0);
  const alertText = immediatePending === 0
    ? "No P1 suggestions are awaiting nurse review"
    : `${immediatePending} P1 ${immediatePending === 1 ? "suggestion is" : "suggestions are"} awaiting nurse review`;
  banner.setAttribute("aria-label", alertText);
  banner.querySelector(".alert-copy strong").textContent = alertText;
  banner.querySelector(".alert-copy span").textContent = immediatePending === 0
    ? "This status reflects saved review decisions, not real-time clinical monitoring."
    : "Review the saved illustrative priority flags and record a nurse decision.";
}

function renderOverview() {
  const rows = sortedPatients()
    .slice(0, 5)
    .map((patient) => `<tr>
      <td data-label="Patient">${patientCell(patient)}</td>
      <td data-label="Symptoms">${escapeHTML(patient.symptoms)}</td>
      <td data-label="AI suggestion">${priorityBadge(patient.priority)}</td>
      <td data-label="Status"><span class="status ${escapeHTML(statusClass(patient.status))}">${escapeHTML(patient.status)}</span></td>
    </tr>`)
    .join("");
  $("overviewRows").innerHTML = rows || '<tr><td class="empty-state" colspan="4">No patients in the queue yet.</td></tr>';
}

function renderQueue() {
  const query = ($("queueSearch").value || "").trim().toLowerCase();
  const priority = $("priorityFilter").value;
  const status = $("statusFilter").value;
  const selectedPriorities = priority.split(",");
  const matchingPatients = sortedPatients().filter((patient) => (
    (priority === "all" || selectedPriorities.includes(patient.priority))
    && (status === "all" || patient.status === status)
    && [patient.id, patient.name, patient.symptoms].join(" ").toLowerCase().includes(query)
  ));

  const rows = matchingPatients.map((patient) => {
    const vitals = patient.vitals || "Not recorded";
    const missing = patient.missing.length
      ? `<small class="table-note">Missing: ${escapeHTML(patient.missing.join(", "))}</small>`
      : '<small class="table-note">All available values entered</small>';
    const action = canWrite() && patient.status === "Pending review"
      ? `<button type="button" class="action-btn" data-review="${escapeHTML(patient.id)}">Review</button>`
      : canWrite()
        ? '<span class="muted">Recorded</span>'
        : '<span class="muted">Read only</span>';
    return `<tr>
      <td data-label="Patient">${patientCell(patient)}</td>
      <td data-label="Symptoms">${escapeHTML(patient.symptoms)}</td>
      <td data-label="Vitals">${escapeHTML(vitals)}${missing}</td>
      <td data-label="AI suggestion">${priorityBadge(patient.priority)}</td>
      <td data-label="Review status"><span class="status ${escapeHTML(statusClass(patient.status))}">${escapeHTML(patient.status)}</span></td>
      <td data-label="Action">${action}</td>
    </tr>`;
  }).join("");
  $("queueRows").innerHTML = rows || '<tr><td class="empty-state" colspan="6">No matching patients found.</td></tr>';
  $("queueUpdated").textContent = `Updated ${nowTime()}`;
  $("queueRows").querySelectorAll("[data-review]").forEach((button) => {
    button.addEventListener("click", () => openReview(button.dataset.review));
  });
}

function renderAudit() {
  const rows = audit.map((entry) => `<tr>
    <td data-label="Time">${escapeHTML(formatAuditTime(entry.createdAt))}</td>
    <td data-label="Patient"><button type="button" class="patient-name" data-patient-profile="${escapeHTML(entry.id)}">${escapeHTML(entry.id)}</button></td>
    <td data-label="Event">${escapeHTML(entry.event)}</td>
    <td data-label="Details">${escapeHTML(entry.detail)}</td>
    <td data-label="Actor">${escapeHTML(entry.actor)}</td>
  </tr>`).join("");
  $("auditRows").innerHTML = rows || '<tr><td class="empty-state" colspan="5">No audit events have been recorded.</td></tr>';
}

function localDateKey(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function renderTrendChart() {
  const range = chartRange;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const dates = Array.from({ length: range }, (_, index) => {
    const date = new Date(today);
    date.setDate(today.getDate() - (range - index - 1));
    return date;
  });
  const counts = new Map(dates.map((date) => [localDateKey(date), 0]));
  patients.filter((patient) => priorityLabels[patient.priority]).forEach((patient) => {
    const assessedAt = new Date(patient.assessedAt || "");
    if (Number.isNaN(assessedAt.getTime())) return;
    const key = localDateKey(assessedAt);
    if (counts.has(key)) counts.set(key, counts.get(key) + 1);
  });
  const points = dates.map((date) => ({
    date,
    key: localDateKey(date),
    count: counts.get(localDateKey(date)) || 0,
    label: range === 7
      ? date.toLocaleDateString([], { weekday: "short" })
      : date.toLocaleDateString([], { day: "numeric" }),
    fullLabel: date.toLocaleDateString([], { dateStyle: "medium" }),
  }));
  const total = points.reduce((sum, point) => sum + point.count, 0);
  $("chartTotal").textContent = String(total);
  $("chartRangeLabel").textContent = `assessments in the last ${range} days`;

  const width = 720;
  const height = 190;
  const left = 35;
  const right = 12;
  const top = 14;
  const bottom = 32;
  const chartWidth = width - left - right;
  const chartHeight = height - top - bottom;
  const maxValue = Math.max(1, ...points.map((point) => point.count));
  const slot = chartWidth / points.length;
  const barWidth = Math.min(34, Math.max(5, slot * .46));
  const yTicks = [...new Set([0, Math.ceil(maxValue / 2), maxValue])];
  const grid = yTicks.map((value) => {
    const y = top + chartHeight - (value / maxValue) * chartHeight;
    return `<line class="chart-gridline" x1="${left}" y1="${y}" x2="${width - right}" y2="${y}" /><text class="chart-axis-label" x="${left - 10}" y="${y + 3}" text-anchor="end">${value}</text>`;
  }).join("");
  const bars = points.map((point, index) => {
    const barHeight = point.count === 0 ? 2 : Math.max(5, (point.count / maxValue) * chartHeight);
    const x = left + index * slot + (slot - barWidth) / 2;
    const y = top + chartHeight - barHeight;
    const labelVisible = range === 7 || index % 5 === 0 || index === points.length - 1;
    return `<g>
      <title>${escapeHTML(point.fullLabel)}: ${point.count} ${point.count === 1 ? "assessment" : "assessments"}</title>
      <rect class="chart-bar${index === points.length - 1 ? " is-latest" : ""}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barWidth.toFixed(1)}" height="${barHeight.toFixed(1)}" rx="3" role="button" tabindex="0" aria-label="${escapeHTML(point.fullLabel)}: ${point.count} ${point.count === 1 ? "assessment" : "assessments"}" data-chart-date="${escapeHTML(point.fullLabel)}" data-chart-value="${point.count}" />
      ${labelVisible ? `<text class="chart-axis-label" x="${(left + index * slot + slot / 2).toFixed(1)}" y="${height - 8}" text-anchor="middle">${escapeHTML(point.label)}</text>` : ""}
    </g>`;
  }).join("");
  $("trendChart").innerHTML = `<svg class="trend-chart" viewBox="0 0 ${width} ${height}" role="group" aria-label="Saved assessment count by day for the last ${range} days">${grid}${bars}</svg>`;
  $("trendChart").querySelectorAll("[data-chart-date]").forEach((bar) => {
    const announceValue = () => {
      const count = Number(bar.dataset.chartValue);
      showToast(`${bar.dataset.chartDate}: ${count} ${count === 1 ? "assessment" : "assessments"}`);
    };
    bar.addEventListener("click", announceValue);
    bar.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        announceValue();
      }
    });
  });
}

function renderPriorityChart() {
  const priorities = Object.keys(priorityLabels);
  const counts = Object.fromEntries(priorities.map((priority) => [
    priority,
    patients.filter((patient) => patient.priority === priority).length,
  ]));
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  $("priorityTotal").textContent = String(total);
  $("priorityGroups").innerHTML = total
    ? priorityGroups.map((group) => {
      const count = group.levels.reduce((sum, level) => sum + counts[level], 0);
      const percentage = (count / total) * 100;
      const levels = group.levels.join(", ");
      return `<button class="priority-group priority-group-${group.tone}" type="button" data-priority-group="${group.filter}" aria-label="Filter queue to ${group.label} (${levels}): ${count} ${count === 1 ? "case" : "cases"}">
        <span class="priority-group-heading"><strong>${group.label}</strong><span>${levels}</span><b>${count}</b></span>
        <span class="priority-track" aria-hidden="true"><span style="width:${percentage.toFixed(1)}%"></span></span>
      </button>`;
    }).join("")
    : '<p class="empty-note priority-empty">No saved patient suggestions yet. Priority levels will appear after an assessment.</p>';
  $("priorityGroups").querySelectorAll("[data-priority-group]").forEach((button) => {
    button.addEventListener("click", () => {
      $("priorityFilter").value = button.dataset.priorityGroup;
      renderQueue();
      showView("queue");
    });
  });
  $("priorityStack").setAttribute(
    "aria-label",
    priorities.map((priority) => `${priority}: ${counts[priority]}`).join(", "),
  );
  $("priorityStack").innerHTML = total
    ? priorities.filter((priority) => counts[priority] > 0).map((priority) => (
      `<span class="priority-segment" data-priority="${priority}" style="width:${(counts[priority] / total) * 100}%" title="${priority}: ${counts[priority]}"></span>`
    )).join("")
    : "";
  $("priorityLegend").innerHTML = priorities.map((priority) => (
    `<button class="priority-legend-button" type="button" data-priority-jump="${priority}" aria-label="Filter queue to ${priority}, ${priorityLabel(priority)}: ${counts[priority]} ${counts[priority] === 1 ? "case" : "cases"}"><span class="priority-dot" data-priority="${priority}" aria-hidden="true"></span><strong>${priority}</strong><span>${escapeHTML(priorityLabel(priority))}</span><span>${counts[priority]}</span></button>`
  )).join("");
  $("priorityLegend").querySelectorAll("[data-priority-jump]").forEach((button) => {
    button.addEventListener("click", () => {
      $("priorityFilter").value = button.dataset.priorityJump;
      renderQueue();
      showView("queue");
    });
  });
}

function renderAIInsights() {
  const assessedPatients = sortedPatients().filter((patient) => priorityLabels[patient.priority]);
  const pending = patients.filter((patient) => patient.status === "Pending review").length;
  $("aiAttention").textContent = pending
    ? `${pending} saved ${pending === 1 ? "case needs" : "cases need"} nurse review`
    : "No pending review decisions";
  if (!assessedPatients.length) {
    $("aiPrimaryInsight").innerHTML = '<p class="empty-note">No saved assessment signals yet. Insights will appear after a patient assessment.</p>';
    return;
  }

  const patient = assessedPatients[0];
  const signal = patient.reason[0] || "No rule signal was recorded for this saved case.";
  const additionalSignals = patient.reason.length - 1;
  $("aiPrimaryInsight").innerHTML = `
    <div class="insight-feature-heading"><span>Highest saved suggestion</span><span class="priority ${escapeHTML(patient.priority.toLowerCase())}">${escapeHTML(patient.priority)} · ${escapeHTML(priorityLabel(patient.priority))}</span></div>
    <strong class="insight-patient">${escapeHTML(patient.name)} <small>· ${escapeHTML(patient.id)}</small></strong>
    <p class="insight-signal">${escapeHTML(signal)}</p>
    <small class="insight-source">${additionalSignals > 0 ? `${additionalSignals} additional saved rule ${additionalSignals === 1 ? "signal" : "signals"}` : "Saved rule explanation"} · nurse review required</small>`;
}

function renderNotifications() {
  const recent = audit.slice(0, 5);
  $("notificationContent").innerHTML = recent.length
    ? recent.map((entry) => `<article class="notification-item"><span aria-hidden="true">↗</span><div><strong>${escapeHTML(entry.event)}</strong><p>${escapeHTML(entry.id)} · ${escapeHTML(entry.detail)}</p><time datetime="${escapeHTML(entry.createdAt || "")}">${escapeHTML(formatAuditTime(entry.createdAt))}</time></div></article>`).join("")
    : '<p class="empty-note">No recent activity has been recorded.</p>';
}

function renderActivity() {
  const recent = audit.slice(0, 6);
  $("activityList").innerHTML = recent.length
    ? recent.map((entry) => `<article class="activity-item"><span class="activity-dot" aria-hidden="true">↗</span><div><b>${escapeHTML(entry.event)}</b><p>${escapeHTML(entry.id)} · ${escapeHTML(entry.detail)} · ${escapeHTML(entry.actor)}</p><small>${escapeHTML(formatAuditTime(entry.createdAt))}</small></div></article>`).join("")
    : '<p class="empty-note">No recent activity has been recorded.</p>';
}

function renderAll() {
  renderStats();
  renderOverview();
  renderQueue();
  renderAudit();
  renderActivity();
  renderTrendChart();
  renderPriorityChart();
  renderAIInsights();
  renderNotifications();
}

function showView(name) {
  if (name === "intake" && !canWrite()) {
    showToast("Your account has read-only access.");
    return;
  }
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("active", view.id === `view-${name}`);
  });
  document.querySelectorAll(".nav-item[data-view]").forEach((button) => {
    const active = button.dataset.view === name;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const labels = {
    overview: "Overview",
    intake: "Patient intake",
    queue: "Triage queue",
    audit: "Audit trail",
    settings: "Settings",
  };
  $("crumb").textContent = labels[name] || name;
  $("sidebar").classList.remove("open");
  $("mobileMenu").setAttribute("aria-expanded", "false");
  $("mobileMenu").setAttribute("aria-label", "Open navigation");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.view));
});
document.querySelectorAll("[data-go]").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.go));
});
document.querySelectorAll("[data-chart-range]").forEach((button) => {
  button.addEventListener("click", () => {
    chartRange = Number(button.dataset.chartRange);
    document.querySelectorAll("[data-chart-range]").forEach((rangeButton) => {
      const selected = rangeButton === button;
      rangeButton.classList.toggle("active", selected);
      rangeButton.setAttribute("aria-pressed", String(selected));
    });
    renderTrendChart();
  });
});
$("mobileMenu").addEventListener("click", () => {
  const open = $("sidebar").classList.toggle("open");
  $("mobileMenu").setAttribute("aria-expanded", String(open));
  $("mobileMenu").setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
});
$("queueSearch").addEventListener("input", renderQueue);
$("priorityFilter").addEventListener("change", renderQueue);
$("statusFilter").addEventListener("change", renderQueue);

const notificationButton = $("notificationButton");
notificationButton.addEventListener("click", () => {
  const panel = $("notificationPanel");
  const open = panel.hidden;
  panel.hidden = !open;
  notificationButton.setAttribute("aria-expanded", String(open));
});
$("notificationAuditButton").addEventListener("click", () => {
  $("notificationPanel").hidden = true;
  notificationButton.setAttribute("aria-expanded", "false");
  showView("audit");
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".notification-wrap")) {
    $("notificationPanel").hidden = true;
    notificationButton.setAttribute("aria-expanded", "false");
  }
});

function applyRolePermissions() {
  const writable = canWrite();
  document.querySelectorAll("[data-write-role]").forEach((element) => {
    element.hidden = !writable;
  });
  $("profileName").textContent = currentUser.email;
  $("profileRole").textContent = `${currentUser.role} · signed in`;
  $("topProfileName").textContent = currentUser.email;
  $("topProfileRole").textContent = `${currentUser.role} · signed in`;
  const avatar = initials(currentUser.email);
  $("profileAvatar").textContent = avatar;
  $("topAvatar").textContent = avatar;
}

$("logoutButton").addEventListener("click", async () => {
  const button = $("logoutButton");
  button.disabled = true;
  try {
    const response = await apiFetch("/api/auth/logout", { method: "POST" });
    if (!response.ok) throw new Error("Could not sign out.");
    window.location.replace("/login");
  } catch (error) {
    console.error("Sign out failed:", error);
    showToast(error.message || "Could not sign out.");
    button.disabled = false;
  }
});

function showToast(message) {
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast.timeoutId);
  showToast.timeoutId = setTimeout(() => toast.classList.remove("show"), 3200);
}

function clearPhotoPreview() {
  if (photoPreviewUrl) URL.revokeObjectURL(photoPreviewUrl);
  photoPreviewUrl = undefined;
  $("photoPreview").removeAttribute("src");
  $("photoPreviewWrap").hidden = true;
}

function photoFileError(file) {
  if (file.size > MAX_PHOTO_BYTES) return "Photo must be 5 MB or smaller.";
  if (file.type && !PHOTO_TYPES.includes(file.type)) return "Choose a JPEG or PNG photo.";
  return "";
}

$("patientPhoto").addEventListener("change", () => {
  clearPhotoPreview();
  const file = $("patientPhoto").files[0];
  if (!file) return;
  const validationError = photoFileError(file);
  if (validationError) {
    $("patientPhoto").value = "";
    showToast(validationError);
    return;
  }
  photoPreviewUrl = URL.createObjectURL(file);
  $("photoPreview").src = photoPreviewUrl;
  $("photoPreviewWrap").hidden = false;
});
$("patientForm").addEventListener("reset", clearPhotoPreview);

let photoTargetId = "";
document.addEventListener("click", (event) => {
  const profileButton = event.target.closest("[data-patient-profile]");
  if (profileButton) {
    openPatientProfile(profileButton.dataset.patientProfile);
    return;
  }
  if (
    $("sidebar").classList.contains("open")
    && !event.target.closest("#sidebar")
    && !event.target.closest("#mobileMenu")
  ) {
    $("sidebar").classList.remove("open");
    $("mobileMenu").setAttribute("aria-expanded", "false");
    $("mobileMenu").setAttribute("aria-label", "Open navigation");
  }
  const photoButton = event.target.closest("[data-photo-upload]");
  if (!photoButton) return;
  photoTargetId = photoButton.dataset.photoUpload;
  $("patientPhotoUpdate").value = "";
  $("patientPhotoUpdate").click();
});

$("patientPhotoUpdate").addEventListener("change", async () => {
  const file = $("patientPhotoUpdate").files[0];
  const patientId = photoTargetId;
  photoTargetId = "";
  if (!file || !patientId) return;
  const validationError = photoFileError(file);
  if (validationError) {
    showToast(validationError);
    return;
  }
  const formData = new FormData();
  formData.append("photo", file);
  try {
    const response = await apiFetch(`/api/patients/${encodeURIComponent(patientId)}/photo`, {
      method: "POST",
      body: formData,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Could not save patient photo.");
    await loadDatabaseData();
    showToast("Patient photo updated.");
  } catch (error) {
    console.error("Photo upload failed:", error);
    showToast(error.message || "Could not save patient photo.");
  } finally {
    $("patientPhotoUpdate").value = "";
  }
});

function triageDemo(data) {
  const symptoms = data.symptoms.toLowerCase();
  const spo2 = Number(data.spo2);
  const heartRate = Number(data.hr);
  const temperature = Number(data.temp);
  const reasons = [];
  if (symptoms.includes("chest") || symptoms.includes("breathlessness")) {
    reasons.push("Chest discomfort or breathlessness reported");
  }
  if (data.spo2 !== "" && spo2 < 90) reasons.push("SpO₂ below illustrative demo threshold (90%)");
  if (data.hr !== "" && heartRate > 120) reasons.push("Heart rate above illustrative demo threshold (120 BPM)");
  if (data.temp !== "" && temperature >= 39) reasons.push("Temperature at or above illustrative demo threshold (39°C)");

  let priority = "P5";
  if (reasons.some((reason) => reason.includes("SpO₂") || reason.includes("Chest") || reason.includes("breathlessness"))) {
    priority = "P1";
  } else if (reasons.length >= 2) {
    priority = "P2";
  } else if (reasons.length === 1) {
    priority = "P3";
  } else if (["pain", "fever", "dizz"].some((word) => symptoms.includes(word))) {
    priority = "P4";
  }

  const missing = [];
  [
    ["bp", "Blood pressure"],
    ["hr", "Heart rate"],
    ["spo2", "SpO₂"],
    ["temp", "Temperature"],
    ["rr", "Respiratory rate"],
  ].forEach(([key, label]) => {
    if (!data[key]) missing.push(label);
  });
  return {
    priority,
    reasons: reasons.length ? reasons : ["No configured demo red flags matched the entered information"],
    missing,
  };
}

$("patientForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = {
    id: $("patientId").value.trim(),
    name: $("patientName").value.trim(),
    age: Number($("age").value),
    sex: $("sex").value,
    symptoms: $("symptoms").value.trim(),
    duration: $("duration").value.trim(),
    history: $("history").value.trim(),
    bp: $("bp").value.trim(),
    hr: $("hr").value.trim(),
    spo2: $("spo2").value.trim(),
    temp: $("temp").value.trim(),
    rr: $("rr").value.trim(),
  };
  if (patients.some((patient) => patient.id.toLowerCase() === data.id.toLowerCase())) {
    showToast("That patient ID already exists.");
    return;
  }

  const submitButton = $("patientForm").querySelector('[type="submit"]');
  const originalLabel = submitButton.innerHTML;
  submitButton.disabled = true;
  submitButton.setAttribute("aria-busy", "true");
  submitButton.textContent = "Saving assessment…";
  try {
    const formData = new FormData();
    Object.entries({ ...data, patient_id: data.id }).forEach(([key, value]) => {
      formData.append(key, String(value));
    });
    const photoFile = $("patientPhoto").files[0];
    if (photoFile) formData.append("photo", photoFile);
    const response = await apiFetch("/api/triage/assess", { method: "POST", body: formData });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Assessment failed.");

    const patient = {
      ...data,
      vitals: [
        data.bp ? `BP ${data.bp}` : "",
        data.hr ? `HR ${data.hr}` : "",
        data.spo2 ? `SpO₂ ${data.spo2}%` : "",
        data.temp ? `Temp ${data.temp}°C` : "",
      ].filter(Boolean).join(" · ") || "No vitals entered",
      priority: result.priority,
      reason: result.reasons,
      wait: "Just now",
      status: "Pending review",
      missing: result.missing,
      hasPhoto: Boolean(photoFile),
    };
    await loadDatabaseData();
    showAssessment(patient);
    $("patientForm").reset();
  } catch (error) {
    console.error("Assessment submission failed:", error);
    showToast(error.message || "The assessment could not be saved.");
  } finally {
    submitButton.disabled = false;
    submitButton.removeAttribute("aria-busy");
    submitButton.innerHTML = originalLabel;
  }
});

function openModal() {
  modalReturnFocus = document.activeElement;
  $("assessmentModal").classList.add("show");
  $("assessmentModal").setAttribute("aria-hidden", "false");
  $("closeModal").focus();
}

function closeModal() {
  $("assessmentModal").classList.remove("show");
  $("assessmentModal").setAttribute("aria-hidden", "true");
  if (modalReturnFocus && document.contains(modalReturnFocus)) modalReturnFocus.focus();
}

function openPatientProfile(patientId) {
  const patient = patients.find((entry) => entry.id === patientId);
  if (!patient) {
    showToast("Patient details are not available.");
    return;
  }
  $("modalKicker").textContent = "PATIENT PROFILE";
  $("modalHeading").textContent = `${patient.name} patient profile`;
  const details = [
    ["Patient ID", patient.id],
    ["Age", `${patient.age} years`],
    ["Sex", patient.sex || "Not specified"],
    ["Duration", patient.duration || "Not recorded"],
  ];
  const reviewAction = canWrite() && patient.status === "Pending review"
    ? '<button type="button" class="btn btn-primary" id="profileReviewButton">Record review</button>'
    : "";
  $("assessmentContent").innerHTML = `
    <div class="profile-hero">${patientAvatar(patient)}<div><h3>${escapeHTML(patient.name)}</h3><p>${escapeHTML(patient.id)} · Added ${escapeHTML(patient.wait)}</p><span class="priority ${escapeHTML(String(patient.priority || "P5").toLowerCase())}">${escapeHTML(patient.priority)} · ${escapeHTML(priorityLabel(patient.priority))}</span></div></div>
    <p class="modal-intro">${escapeHTML(patient.symptoms)}</p>
    <div class="profile-detail-grid">${details.map(([label, value]) => `<div class="detail-tile"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></div>`).join("")}</div>
    ${vitalConstellation(patient)}
    ${explanationPanel(patient.reason, patient.missing)}
    ${patient.history ? `<div class="detail-tile"><span>History supplied</span><strong>${escapeHTML(patient.history)}</strong></div>` : ""}
    <div class="modal-actions">${reviewAction}<button type="button" class="btn btn-secondary" id="profileCloseButton">Close profile</button></div>
    <p class="modal-disclaimer">Synthetic-data prototype. This is not a diagnosis or clinical advice.</p>`;
  openModal();
  $("profileCloseButton").addEventListener("click", closeModal);
  if (canWrite() && patient.status === "Pending review") {
    $("profileReviewButton").addEventListener("click", () => openReview(patient.id));
  }
}

function vitalConstellation(patient) {
  const metrics = [
    { key: "bp", label: "Blood pressure", value: patient.bp },
    { key: "hr", label: "Heart rate", value: patient.hr, unit: "BPM" },
    { key: "spo2", label: "SpO₂", value: patient.spo2, unit: "%" },
    { key: "temp", label: "Temperature", value: patient.temp, unit: "°C" },
    { key: "rr", label: "Respiratory rate", value: patient.rr, unit: "breaths/min" },
  ];
  const recorded = metrics.filter(({ value }) => value !== null && value !== undefined && value !== "").length;
  const nodes = metrics.map(({ key, label, value, unit }) => {
    const hasValue = value !== null && value !== undefined && value !== "";
    const displayValue = hasValue ? `${value}${unit ? ` ${unit}` : ""}` : "Not recorded";
    return `<article class="vital-node${hasValue ? "" : " is-missing"}" role="listitem" tabindex="0" aria-label="${escapeHTML(label)}: ${escapeHTML(displayValue)}" data-vital="${key}">
      <span class="vital-orbit" aria-hidden="true"><i></i></span>
      <span class="vital-label">${escapeHTML(label)}</span>
      <strong>${escapeHTML(displayValue)}</strong>
    </article>`;
  }).join("");
  return `<section class="vital-chart" aria-labelledby="vitalChartTitle">
    <div class="vital-chart-heading"><div><p class="panel-kicker">VITAL SIGNALS</p><h3 id="vitalChartTitle">Recorded observations</h3></div><span class="vital-count">${recorded}/5 recorded</span></div>
    <div class="vital-constellation" role="list">${nodes}</div>
    <p class="vital-chart-note">Recorded values only · no reference ranges or clinical interpretation.</p>
  </section>`;
}

function explanationPanel(reasons, missing) {
  const signals = reasons.map((reason, index) => `<li class="explanation-signal" tabindex="0">
    <span class="signal-index" aria-hidden="true">${String(index + 1).padStart(2, "0")}</span>
    <span>${escapeHTML(reason)}</span>
  </li>`).join("");
  const missingNote = missing.length
    ? `<p class="explanation-missing"><strong>Missing values</strong><span>${escapeHTML(missing.join(", "))}. Missing data is not assumed normal.</span></p>`
    : '<p class="explanation-missing is-clear"><strong>Missing values</strong><span>No required vital values were reported missing.</span></p>';
  return `<section class="reason-box explanation-panel">
    <div class="explanation-heading"><span class="explanation-orbit" aria-hidden="true"><i></i></span><div><strong>AI explanation · illustrative only</strong><small>Rule signals from the saved case data</small></div></div>
    <div class="explanation-flow"><span class="flow-label">CASE INPUT</span><span class="flow-connector" aria-hidden="true"></span><ol class="explanation-signals">${signals}</ol></div>
    ${missingNote}
    <p class="explanation-note">Illustrative rules only · no confidence score or clinical interpretation is shown.</p>
  </section>`;
}

function showAssessment(patient) {
  $("modalKicker").textContent = "ASSESSMENT COMPLETE";
  $("modalHeading").textContent = "Triage assessment result";
  const priorityColor = patient.priority === "P1"
    ? "#bd4f4f"
    : patient.priority === "P2" ? "#b97736" : "#0e766e";
  $("assessmentContent").innerHTML = `
    <div class="profile-hero">${patientAvatar(patient)}<div><h3>${escapeHTML(patient.name)}</h3><p>${escapeHTML(patient.id)} · ${escapeHTML(patient.age)} years</p></div></div>
    <div class="result-priority" style="color:${priorityColor}">${escapeHTML(patient.priority)} · ${escapeHTML(priorityLabel(patient.priority))}</div>
    <p class="modal-intro">This is an illustrative decision-support suggestion. A qualified nurse must review the case and decide the next action.</p>
    ${vitalConstellation(patient)}
    ${explanationPanel(patient.reason, patient.missing)}
    <div class="modal-actions"><button type="button" class="btn btn-primary" id="modalReview">Review decision</button><button type="button" class="btn btn-secondary" id="modalClose2">Close</button></div>`;
  openModal();
  $("modalReview").addEventListener("click", () => openReview(patient.id));
  $("modalClose2").addEventListener("click", closeModal);
}

function openReview(patientId) {
  if (!canWrite()) return;
  const patient = patients.find((entry) => entry.id === patientId);
  if (!patient) return;
  $("modalKicker").textContent = "NURSE REVIEW";
  $("modalHeading").textContent = "Record triage review decision";
  $("assessmentContent").innerHTML = `
    <h2>Record review decision</h2>
    <p class="modal-intro">Suggested priority: <span class="priority ${escapeHTML(patient.priority.toLowerCase())}">${escapeHTML(patient.priority)} · ${escapeHTML(priorityLabel(patient.priority))}</span></p>
    ${vitalConstellation(patient)}
    ${explanationPanel(patient.reason, patient.missing)}
    <label class="review-note-label" for="nurseNote">Reviewer note (optional)<textarea id="nurseNote" rows="3" maxlength="2000" placeholder="Add a synthetic review note…"></textarea></label>
    <div class="modal-actions"><button type="button" class="btn btn-primary" id="confirmBtn">Confirm</button><button type="button" class="btn btn-secondary" id="overrideBtn">Override</button><button type="button" class="btn btn-secondary" id="abstainBtn">Abstain</button></div>
    <p class="modal-disclaimer">Authenticated demo action. This does not route or treat a real patient.</p>`;
  openModal();

  [
    ["confirmBtn", "Confirmed"],
    ["overrideBtn", "Overridden"],
    ["abstainBtn", "Abstained"],
  ].forEach(([buttonId, status]) => {
    $(buttonId).addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      const note = $("nurseNote").value.trim();
      try {
        const response = await apiFetch(`/api/patients/${encodeURIComponent(patient.id)}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status, note }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Review failed.");
        await loadDatabaseData();
        closeModal();
        showToast(`Review ${status.toLowerCase()} for ${patient.id}.`);
      } catch (error) {
        console.error("Review submission failed:", error);
        showToast(error.message || "The review could not be saved.");
        button.disabled = false;
      }
    });
  });
}

$("closeModal").addEventListener("click", closeModal);
$("assessmentModal").addEventListener("click", (event) => {
  if (event.target === $("assessmentModal")) closeModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if ($("assessmentModal").classList.contains("show")) closeModal();
    $("notificationPanel").hidden = true;
    notificationButton.setAttribute("aria-expanded", "false");
    $("sidebar").classList.remove("open");
    $("mobileMenu").setAttribute("aria-expanded", "false");
    $("mobileMenu").setAttribute("aria-label", "Open navigation");
  }
  if (event.key === "Tab" && $("assessmentModal").classList.contains("show")) {
    const focusable = [...$("assessmentModal").querySelectorAll("button:not(:disabled), textarea, input, select, [tabindex]:not([tabindex='-1'])")];
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
});

$("exportAudit").addEventListener("click", () => {
  const rows = [
    ["Time", "Patient ID", "Event", "Details", "Actor"],
    ...audit.map((entry) => [formatAuditTime(entry.createdAt), entry.id, entry.event, entry.detail, entry.actor]),
  ];
  const csv = rows.map((row) => row.map((value) => (
    `"${String(value ?? "").replace(/"/g, '""')}"`
  )).join(",")).join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "triageai-audit-log.csv";
  link.click();
  URL.revokeObjectURL(url);
  showToast("Audit CSV exported.");
});

function parseJsonArray(value, fallback = []) {
  try {
    const parsed = JSON.parse(value || "[]");
    return Array.isArray(parsed) ? parsed : fallback;
  } catch {
    return fallback;
  }
}

let dataRefreshTask = null;
function loadDatabaseData({ silent = false } = {}) {
  if (!dataRefreshTask) {
    dataRefreshTask = refreshDatabaseData(silent).finally(() => {
      dataRefreshTask = null;
    });
  }
  return dataRefreshTask;
}

async function refreshDatabaseData(silent) {
  const mainContent = $("mainContent");
  mainContent.setAttribute("aria-busy", "true");
  try {
    const [patientResponse, auditResponse] = await Promise.all([
      apiFetch("/api/patients"),
      apiFetch("/api/audit"),
    ]);
    if (!patientResponse.ok || !auditResponse.ok) {
      throw new Error("Could not load saved patient and audit records.");
    }
    const [patientData, auditData] = await Promise.all([
      patientResponse.json(),
      auditResponse.json(),
    ]);
    patients = patientData.patients.map((row) => {
      const vitals = [
        row.bp ? `BP ${row.bp}` : "",
        row.hr ? `HR ${row.hr}` : "",
        row.spo2 ? `SpO₂ ${row.spo2}%` : "",
        row.temp ? `Temp ${row.temp}°C` : "",
        row.rr ? `RR ${row.rr}` : "",
      ].filter(Boolean).join(" · ");
      return {
        id: row.id,
        name: row.name,
        age: row.age,
        sex: row.sex,
        symptoms: row.symptoms,
        duration: row.duration,
        history: row.history,
        bp: row.bp,
        hr: row.hr,
        spo2: row.spo2,
        temp: row.temp,
        rr: row.rr,
        vitals: vitals || "Not recorded",
        priority: row.priority || "",
        reason: parseJsonArray(row.reasons_json, ["Assessment pending"]),
        assessedAt: row.assessed_at,
        createdAt: row.created_at,
        wait: relativeTime(row.assessed_at || row.created_at),
        status: row.review_status || "Pending review",
        missing: parseJsonArray(row.missing_json),
        hasPhoto: Boolean(row.has_photo),
      };
    });
    audit = auditData.audit.map((row) => ({
      createdAt: row.created_at,
      id: row.patient_id,
      event: row.event,
      detail: row.details || "",
      actor: row.actor,
      time: formatAuditTime(row.created_at),
    }));
    renderAll();
    $("systemStatus").dataset.state = "online";
    $("systemStatusLabel").textContent = "System Online";
    $("activitySync").dataset.state = "online";
    $("activitySync").textContent = `Synced ${nowTime()}`;
  } catch (error) {
    console.error("Database load failed:", error);
    const alreadyOffline = $("systemStatus").dataset.state === "offline";
    $("systemStatus").dataset.state = "offline";
    $("systemStatusLabel").textContent = "Connection issue";
    $("activitySync").dataset.state = "offline";
    $("activitySync").textContent = "Refresh unavailable";
    $("overviewRows").innerHTML = '<tr><td class="empty-state" colspan="4">Could not load patient records. Refresh to try again.</td></tr>';
    $("queueRows").innerHTML = '<tr><td class="empty-state" colspan="6">Could not load patient records. Refresh to try again.</td></tr>';
    $("auditRows").innerHTML = '<tr><td class="empty-state" colspan="5">Could not load audit records. Refresh to try again.</td></tr>';
    $("priorityGroups").innerHTML = '<p class="empty-note priority-empty">Saved priorities are unavailable while the database connection is interrupted.</p>';
    $("aiPrimaryInsight").innerHTML = '<p class="empty-note">Saved insights are unavailable while the database connection is interrupted.</p>';
    if (!silent || !alreadyOffline) showToast(error.message || "Could not load saved records.");
  } finally {
    mainContent.setAttribute("aria-busy", "false");
  }
}

$("currentYear").textContent = String(new Date().getFullYear());
function updateCommandClock() {
  const currentTime = new Date();
  $("todayLabel").textContent = currentTime.toLocaleDateString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const clock = $("commandClock");
  clock.dateTime = currentTime.toISOString();
  clock.textContent = currentTime.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}
updateCommandClock();
window.setInterval(updateCommandClock, 1000);

async function initializeSession() {
  try {
    const userResponse = await apiFetch("/api/auth/me");
    if (!userResponse.ok) {
      window.location.replace("/login");
      return;
    }
    currentUser = (await userResponse.json()).user;
    const csrfResponse = await apiFetch("/api/auth/csrf");
    if (!csrfResponse.ok) throw new Error("Could not initialize the secure session.");
    csrfToken = (await csrfResponse.json()).csrf_token;
    applyRolePermissions();
    await loadDatabaseData();
    window.setInterval(() => {
      if (document.visibilityState === "visible") loadDatabaseData({ silent: true });
    }, 30_000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") loadDatabaseData({ silent: true });
    });
  } catch (error) {
    console.error("Session initialization failed:", error);
    showToast(error.message || "Could not initialize the secure session.");
  }
}

initializeSession();
