// Shared frontend API, notification, and UI helpers

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatCurrency(val) {
  const num = Number(val || 0);
  return "₹" + num.toFixed(2);
}

function formatDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function statusBadge(status) {
  const map = {
    Pending: "bg-warning text-dark",
    Accepted: "bg-info text-dark",
    Processing: "bg-primary text-white",
    "Ready for Pickup": "bg-success text-white",
    Collected: "bg-dark text-white",
    Rejected: "bg-danger text-white",
    Cancelled: "bg-secondary text-white",
  };
  const cls = map[status] || "bg-secondary text-white";
  return `<span class="badge rounded-pill ${cls}">${escapeHtml(status)}</span>`;
}

function paymentBadge(status) {
  const map = {
    unpaid: "bg-warning-subtle text-warning-emphasis border border-warning-subtle",
    submitted: "bg-info-subtle text-info-emphasis border border-info-subtle",
    paid: "bg-success-subtle text-success-emphasis border border-success-subtle",
    failed: "bg-danger-subtle text-danger-emphasis border border-danger-subtle",
  };
  const labelMap = {
    unpaid: "UPI Unpaid",
    submitted: "UTR Submitted",
    paid: "Paid",
    failed: "Payment Failed",
  };
  const cls = map[status] || "bg-secondary-subtle text-secondary-emphasis";
  const label = labelMap[status] || status;
  return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
}

async function apiFetch(url, options = {}) {
  const opts = {
    credentials: "same-origin",
    ...options,
  };
  const token = localStorage.getItem("pq_token");
  const headers = new Headers(options.headers || {});
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (opts.body && !(opts.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  opts.headers = headers;

  const res = await fetch(url, opts);
  let data = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    data = await res.text();
  }

  if (!res.ok) {
    const detail = (data && data.detail) || (typeof data === "string" && data) || `Request failed (${res.status})`;
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return data;
}

function showToast(message, type = "primary") {
  const container = document.getElementById("pqToastContainer");
  if (!container) return;
  const id = "toast-" + Date.now() + "-" + Math.floor(Math.random() * 1000);
  const bgMap = {
    primary: "text-bg-primary",
    success: "text-bg-success",
    danger: "text-bg-danger",
    warning: "text-bg-warning",
    info: "text-bg-info",
  };
  const cls = bgMap[type] || "text-bg-primary";
  const html = `
    <div id="${id}" class="toast align-items-center ${cls} border-0" role="alert" aria-live="assertive" aria-atomic="true">
      <div class="d-flex">
        <div class="toast-body">${escapeHtml(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
      </div>
    </div>`;
  container.insertAdjacentHTML("beforeend", html);
  const el = document.getElementById(id);
  const toast = new bootstrap.Toast(el, { delay: 4500 });
  toast.show();
  el.addEventListener("hidden.bs.toast", () => el.remove());
}

async function logoutUser() {
  try {
    await apiFetch("/api/auth/logout", { method: "POST" });
  } catch (_) {
    // ignore
  }
  localStorage.removeItem("pq_token");
  window.location.href = "/login";
}

// Notification polling
let _lastNotifIds = new Set();
let _notifInitialized = false;

async function refreshNotifications() {
  const listEl = document.getElementById("pqNotifList");
  const badgeEl = document.getElementById("pqNotifBadge");
  if (!listEl || !badgeEl) return;

  try {
    const data = await apiFetch("/api/notifications?limit=20");
    const count = data.unread_count || 0;
    if (count > 0) {
      badgeEl.textContent = count > 99 ? "99+" : String(count);
      badgeEl.classList.remove("d-none");
    } else {
      badgeEl.classList.add("d-none");
    }

    const items = data.notifications || [];
    if (_notifInitialized) {
      for (const n of items) {
        if (!n.is_read && !_lastNotifIds.has(n.id)) {
          showToast(`${n.title}: ${n.message}`, n.notif_type === "danger" ? "danger" : n.notif_type === "success" ? "success" : "info");
        }
      }
    }
    _lastNotifIds = new Set(items.map((n) => n.id));
    _notifInitialized = true;

    if (items.length === 0) {
      listEl.innerHTML = `<div class="p-3 text-center text-muted small">No notifications yet.</div>`;
      return;
    }

    listEl.innerHTML = items
      .map(
        (n) => `
      <button type="button" class="dropdown-item notif-item py-2 px-3 border-bottom text-wrap ${n.is_read ? "" : "unread"}"
              onclick="markNotificationRead(${n.id})">
        <div class="d-flex justify-content-between align-items-start gap-2">
          <strong class="small">${escapeHtml(n.title)}</strong>
          <span class="text-muted" style="font-size: 0.7rem; white-space: nowrap;">${formatDateTime(n.created_at)}</span>
        </div>
        <div class="small text-muted mt-1">${escapeHtml(n.message)}</div>
      </button>`
      )
      .join("");
  } catch (_) {
    // User might not be logged in
  }
}

async function markNotificationRead(id) {
  try {
    await apiFetch(`/api/notifications/${id}/read`, { method: "POST" });
    await refreshNotifications();
  } catch (_) {
    // ignore
  }
}

async function markAllNotificationsRead() {
  try {
    await apiFetch("/api/notifications/read-all", { method: "POST" });
    await refreshNotifications();
  } catch (_) {
    // ignore
  }
}

document.addEventListener("DOMContentLoaded", () => {
  if (document.getElementById("pqNotifList")) {
    refreshNotifications();
    setInterval(refreshNotifications, 10000);
  }
});
