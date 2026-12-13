const API_BASE = "http://127.0.0.1:8000";

const refreshBtn = document.getElementById("refresh-btn");
const submitBtn = document.getElementById("submit-btn");
const form = document.getElementById("message-form");
const banner = document.getElementById("banner");
const formStatus = document.getElementById("form-status");
const backendStatus = document.getElementById("backend-status");
const listEl = document.getElementById("message-list");
const listMeta = document.getElementById("list-meta");

function showBanner(text, kind) {
  banner.hidden = !text;
  banner.textContent = text || "";
  banner.className = `banner ${kind || "info"}`;
}

function formatTime(unixSeconds) {
  if (unixSeconds == null || Number.isNaN(Number(unixSeconds))) {
    return "Unknown time";
  }
  const date = new Date(Number(unixSeconds) * 1000);
  if (Number.isNaN(date.getTime())) {
    return String(unixSeconds);
  }
  return date.toLocaleString();
}

function priorityClass(label) {
  const key = String(label || "UNKNOWN").toLowerCase();
  if (["low", "medium", "high", "critical"].includes(key)) {
    return key;
  }
  return "unknown";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function fetchJson(path, options) {
  const response = await fetch(`${API_BASE}${path}`, options);
  let data = null;
  try {
    data = await response.json();
  } catch (_err) {
    data = null;
  }
  if (!response.ok) {
    const detail = data && data.detail ? data.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return data;
}
  
let currentPriority = "ALL";
let allMessages = [];

document.querySelectorAll(".filter-btn").forEach((button) => {
  button.addEventListener("click", () => {
    currentPriority = button.dataset.priority;

    document.querySelectorAll(".filter-btn").forEach((item) => {
      item.classList.toggle("active", item === button);
    });

    renderMessages({ messages: allMessages, count: allMessages.length });
  });
});



function renderMessages(payload) {
  allMessages = payload.messages || [];
  const messages = currentPriority === "ALL"
    ? allMessages
    : allMessages.filter((item) =>
        String(item.priority_label || "").toUpperCase() === currentPriority
      );

  // Summary stats describe the full stored set; only "Shown" reflects the filter.
  const total = payload.count ?? allMessages.length;
  const critical = allMessages.filter((item) => item.priority_label === "CRITICAL").length;
  const sos = allMessages.filter((item) => item.is_sos_button).length;

  document.getElementById("stat-total").textContent = String(total);
  document.getElementById("stat-critical").textContent = String(critical);
  document.getElementById("stat-sos").textContent = String(sos);
  document.getElementById("stat-shown").textContent = String(messages.length);

  const filterActive = currentPriority !== "ALL";

  if (messages.length > 0) {
    if (filterActive) {
      listMeta.textContent = `Showing ${messages.length} matching message${messages.length === 1 ? "" : "s"} (of ${total} total).`;
    } else if (total > allMessages.length) {
      listMeta.textContent = `Showing the latest ${allMessages.length} of ${total} saved messages.`;
    } else {
      listMeta.textContent = `${total} message${total === 1 ? "" : "s"} in the database.`;
    }
  } else if (total > 0 && filterActive) {
    listMeta.textContent = `${total} message${total === 1 ? "" : "s"} stored, but none match the ${currentPriority} filter.`;
  } else {
    listMeta.textContent = "No saved messages yet.";
  }

  if (messages.length === 0) {
    if (total === 0) {
      listEl.innerHTML = '<p class="empty">No disaster messages have been stored yet. Submit one with the form.</p>';
    } else {
      listEl.innerHTML = `<p class="empty">No messages match the ${currentPriority} filter. Select "All Messages" or another priority.</p>`;
    }
    return;
  }

  listEl.innerHTML = messages
    .map((item) => {
      const level = priorityClass(item.priority_label);
      const sosMarkup = item.is_sos_button ? '<span class="sos-flag">SOS</span>' : "<span>No SOS</span>";
      const coords =
        item.latitude != null && item.longitude != null
          ? `${item.latitude}, ${item.longitude}`
          : "No coordinates";
      return `
        <article class="card ${level}">
          <div class="card-top">
            <span class="sender">${escapeHtml(item.sender_id)}</span>
            <span class="badge ${level}">${escapeHtml(item.priority_label || "UNKNOWN")}</span>
          </div>
          <p class="meta">${escapeHtml(formatTime(item.timestamp))} · ${escapeHtml(item.processing_status || "Unknown")} · ${sosMarkup}</p>
          <p>${escapeHtml(item.message)}</p>
          <p class="meta">${escapeHtml(coords)}</p>
        </article>
      `;
    })
    .join("");
}

async function loadMessages(options) {
  const silent = options && options.silent;
  refreshBtn.disabled = true;
  if (!silent) {
    showBanner("Loading messages from the gateway…", "info");
  }
  try {
    const payload = await fetchJson("/api/v1/messages?limit=200&offset=0");
    renderMessages(payload);
    backendStatus.textContent = "Backend online";
    backendStatus.className = "status-pill ok";
    if (!silent) {
      showBanner("Message list updated.", "success");
    }
  } catch (err) {
    backendStatus.textContent = "Backend unreachable";
    backendStatus.className = "status-pill bad";
    showBanner(
      `Could not load messages. Start the FastAPI app on port 8000. ${err.message}`,
      "error"
    );
  } finally {
    refreshBtn.disabled = false;
  }
}

function parseOptionalNumber(value) {
  const trimmed = String(value || "").trim();
  if (!trimmed) {
    return null;
  }
  const number = Number(trimmed);
  if (Number.isNaN(number)) {
    throw new Error("Latitude and longitude must be numbers.");
  }
  return number;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  formStatus.textContent = "";
  submitBtn.disabled = true;
  showBanner("Sending message to the gateway…", "info");

  try {
    const body = {
      sender_id: document.getElementById("sender_id").value.trim(),
      message: document.getElementById("message").value.trim(),
      is_sos_button: document.getElementById("is_sos_button").checked,
    };
    const latitude = parseOptionalNumber(document.getElementById("latitude").value);
    const longitude = parseOptionalNumber(document.getElementById("longitude").value);
    if (latitude != null) {
      body.latitude = latitude;
    }
    if (longitude != null) {
      body.longitude = longitude;
    }

    const result = await fetchJson("/api/v1/ingress/packet", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    if (result.status === "DISCARDED") {
      formStatus.textContent = result.reason || "Duplicate packet discarded.";
      showBanner(result.reason || "Duplicate packet was not stored.", "error");
    } else {
      formStatus.textContent = `Stored as ${result.packet_id || "new packet"} (${result.status}).`;
      showBanner(`Message processed: ${result.packet_id || "saved"}.`, "success");
      form.reset();
    }
    await loadMessages({ silent: true });
  } catch (err) {
    formStatus.textContent = err.message;
    showBanner(`Send failed: ${err.message}`, "error");
  } finally {
    submitBtn.disabled = false;
  }
});

refreshBtn.addEventListener("click", () => {
  loadMessages();
});

loadMessages();
