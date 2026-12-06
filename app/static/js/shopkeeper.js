// Shopkeeper Dashboard Controller

let shopDashboardData = null;
let html5QrScanner = null;

async function loadShopDashboard() {
  try {
    const data = await apiFetch("/api/shops/me/dashboard");
    shopDashboardData = data;
    const s = data.shop;
    const st = data.stats;

    document.getElementById("skShopCode").textContent = s.code;
    document.getElementById("skShopName").textContent = s.name;
    document.getElementById("skShopAddress").textContent = `${s.address} (${s.campus_area}) • ${s.operating_hours}`;
    document.getElementById("skShopUpi").textContent = s.upi_id;

    const badge = document.getElementById("skShopStatusBadge");
    badge.className = `badge ${s.is_open ? "bg-success" : "bg-danger"}`;
    badge.textContent = s.is_open ? "Open for Orders" : "Closed";

    document.getElementById("statPending").textContent = st.pending;
    document.getElementById("statQueue").textContent = st.accepted + st.processing;
    document.getElementById("statReady").textContent = st.ready_for_pickup;
    document.getElementById("statCollected").textContent = st.collected;
    document.getElementById("statRevenue").textContent = "₹" + Number(st.total_revenue || 0).toFixed(0);
    document.getElementById("statUpiVerify").textContent = st.pending_payment_verifications;

    populateSettingsForms(s);
  } catch (err) {
    showToast("Failed to load dashboard: " + err.message, "danger");
  }
}

function populateSettingsForms(shop) {
  // Only populate if user isn't actively typing inside settings
  const activeTag = document.activeElement ? document.activeElement.tagName : "";
  const insideSettings = document.activeElement && document.activeElement.closest("#skTabSettings");
  if (insideSettings && (activeTag === "INPUT" || activeTag === "TEXTAREA")) return;

  const p = shop.pricing || {};
  document.getElementById("prBwSingle").value = p.bw_single_price ?? "2.00";
  document.getElementById("prBwDouble").value = p.bw_double_price ?? "1.50";
  document.getElementById("prColorSingle").value = p.color_single_price ?? "10.00";
  document.getElementById("prColorDouble").value = p.color_double_price ?? "8.50";
  document.getElementById("prA4").value = p.a4_multiplier ?? "1.00";
  document.getElementById("prA3").value = p.a3_multiplier ?? "2.00";
  document.getElementById("prLetter").value = p.letter_multiplier ?? "1.00";
  document.getElementById("prLegal").value = p.legal_multiplier ?? "1.25";
  document.getElementById("prBinding").value = p.binding_fee ?? "20.00";

  document.getElementById("spName").value = shop.name || "";
  document.getElementById("spPpm").value = shop.pages_per_minute || 15;
  document.getElementById("spAddress").value = shop.address || "";
  document.getElementById("spCampus").value = shop.campus_area || "";
  document.getElementById("spHours").value = shop.operating_hours || "";
  document.getElementById("spUpi").value = shop.upi_id || "";
  document.getElementById("spPhone").value = shop.phone || "";
  document.getElementById("spDesc").value = shop.description || "";
  document.getElementById("spColorSupport").checked = Boolean(shop.supports_color);
}

async function loadShopOrders() {
  try {
    const statusFilter = document.getElementById("skOrderStatusFilter").value;
    const search = document.getElementById("skOrderSearch").value.trim();

    const activeOrders = await apiFetch("/api/orders?scope=active");
    const params = new URLSearchParams();
    if (statusFilter) params.set("status", statusFilter);
    if (search) params.set("search", search);
    const allOrders = await apiFetch(`/api/orders${params.toString() ? "?" + params.toString() : ""}`);

    renderPendingOrders(activeOrders.filter((o) => o.status === "Pending"));
    renderActiveQueue(activeOrders.filter((o) => o.status === "Accepted" || o.status === "Processing"));
    renderReadyOrders(activeOrders.filter((o) => o.status === "Ready for Pickup"));
    renderAllOrdersTable(allOrders);
  } catch (err) {
    showToast("Failed to load orders: " + err.message, "danger");
  }
}

function orderSpecsHtml(o) {
  return `
    <div class="small text-muted">
      <strong class="text-dark"><i class="bi bi-file-earmark-pdf me-1"></i>${escapeHtml(o.document.original_filename)}</strong><br/>
      ${o.selected_pages_count}p (${escapeHtml(o.page_range)}) × ${o.copies} copies •
      <span class="fw-semibold">${o.color_mode === "color" ? "Color" : "B&W"}</span> •
      ${o.print_side}-sided • ${escapeHtml(o.paper_size)}
      ${o.binding ? ' • <span class="badge bg-info-subtle text-info-emphasis">Binding</span>' : ""}
      ${o.special_instructions ? `<div class="mt-1 text-primary"><i class="bi bi-chat-left-text me-1"></i>${escapeHtml(o.special_instructions)}</div>` : ""}
    </div>`;
}

function renderPendingOrders(orders) {
  const el = document.getElementById("skPendingList");
  if (!orders.length) {
    el.innerHTML = `<div class="text-center py-4 text-muted small">No pending incoming orders.</div>`;
    return;
  }
  el.innerHTML = orders
    .map(
      (o) => `
    <div class="border rounded-3 p-3 bg-light-subtle">
      <div class="d-flex justify-content-between align-items-center mb-2">
        <div>
          <span class="token-pill">${escapeHtml(o.token_number)}</span>
          ${paymentBadge(o.payment ? o.payment.status : "unpaid")}
        </div>
        <strong class="text-primary">${formatCurrency(o.total_amount)}</strong>
      </div>
      <div class="small mb-2"><strong>${escapeHtml(o.student_name)}</strong> (${escapeHtml(o.student_phone)})</div>
      ${orderSpecsHtml(o)}
      <div class="d-flex flex-wrap gap-2 mt-3">
        <button type="button" class="btn btn-sm btn-primary" onclick="changeOrderStatus(${o.id}, 'Accepted')">
          <i class="bi bi-check-lg me-1"></i>Accept
        </button>
        <button type="button" class="btn btn-sm btn-outline-danger" onclick="openRejectModal(${o.id})">
          <i class="bi bi-x-lg me-1"></i>Reject
        </button>
        <button type="button" class="btn btn-sm btn-outline-secondary ms-auto" onclick="openPdfPreview(${o.document.id}, '${escapeHtml(o.document.original_filename)}')">
          <i class="bi bi-eye me-1"></i>PDF
        </button>
      </div>
    </div>`
    )
    .join("");
}

function renderActiveQueue(orders) {
  const el = document.getElementById("skActiveQueueList");
  if (!orders.length) {
    el.innerHTML = `<div class="text-center py-4 text-muted small">Active print queue is clear.</div>`;
    return;
  }
  el.innerHTML = orders
    .map((o) => {
      const payStatus = o.payment ? o.payment.status : "unpaid";
      return `
      <div class="border rounded-3 p-3">
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
          <div class="d-flex align-items-center gap-2">
            <span class="badge bg-light text-dark border">#${o.queue_position || "-"}</span>
            <span class="token-pill">${escapeHtml(o.token_number)}</span>
            ${statusBadge(o.status)}
            ${paymentBadge(payStatus)}
          </div>
          <div class="small text-muted">Priority: <strong>${o.queue_priority}</strong> • ${formatCurrency(o.total_amount)}</div>
        </div>
        <div class="small mb-2"><strong>${escapeHtml(o.student_name)}</strong> • ${escapeHtml(o.student_phone)}</div>
        ${orderSpecsHtml(o)}
        <div class="d-flex flex-wrap gap-2 mt-3">
          ${
            o.status === "Accepted"
              ? `<button type="button" class="btn btn-sm btn-primary" onclick="changeOrderStatus(${o.id}, 'Processing')">
                   <i class="bi bi-play-fill me-1"></i>Start Printing
                 </button>`
              : ""
          }
          <button type="button" class="btn btn-sm btn-success" onclick="changeOrderStatus(${o.id}, 'Ready for Pickup')">
            <i class="bi bi-check2-circle me-1"></i>Mark Ready for Pickup
          </button>
          ${
            payStatus !== "paid"
              ? `<button type="button" class="btn btn-sm btn-outline-success" onclick="verifyPayment(${o.id}, 'paid')">Confirm Paid</button>`
              : ""
          }
          <div class="btn-group btn-group-sm ms-auto">
            <button type="button" class="btn btn-outline-secondary" title="Move Up Priority" onclick="adjustPriority(${o.id}, ${o.queue_priority + 1})">
              <i class="bi bi-arrow-up"></i>
            </button>
            <button type="button" class="btn btn-outline-secondary" title="Move Down Priority" onclick="adjustPriority(${o.id}, ${Math.max(-10, o.queue_priority - 1)})">
              <i class="bi bi-arrow-down"></i>
            </button>
            <button type="button" class="btn btn-outline-dark" onclick="openPdfPreview(${o.document.id}, '${escapeHtml(o.document.original_filename)}')">
              <i class="bi bi-file-pdf me-1"></i>View PDF
            </button>
          </div>
        </div>
      </div>`;
    })
    .join("");
}

function renderReadyOrders(orders) {
  const el = document.getElementById("skReadyList");
  if (!orders.length) {
    el.innerHTML = `<div class="col-12 text-center py-4 text-muted small">No orders waiting for customer pickup.</div>`;
    return;
  }
  el.innerHTML = orders
    .map((o) => {
      const payStatus = o.payment ? o.payment.status : "unpaid";
      return `
      <div class="col-md-6">
        <div class="border rounded-3 p-3 h-100">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <div>
              <span class="token-pill me-1">${escapeHtml(o.token_number)}</span>
              ${paymentBadge(payStatus)}
            </div>
            <strong>${formatCurrency(o.total_amount)}</strong>
          </div>
          <div class="small mb-1"><strong>${escapeHtml(o.student_name)}</strong> (${escapeHtml(o.student_phone)})</div>
          <div class="small text-muted mb-3">${escapeHtml(o.document.original_filename)} • ${o.selected_pages_count}p × ${o.copies}</div>
          <div class="d-flex flex-wrap gap-2">
            ${
              payStatus !== "paid"
                ? `<button type="button" class="btn btn-sm btn-outline-success" onclick="verifyPayment(${o.id}, 'paid')">Confirm Payment Paid</button>`
                : ""
            }
            <button type="button" class="btn btn-sm btn-success ms-auto" onclick="prefillVerify('${escapeHtml(o.token_number)}')">
              <i class="bi bi-qr-code-scan me-1"></i>Verify QR / Collect
            </button>
          </div>
        </div>
      </div>`;
    })
    .join("");
}

function renderAllOrdersTable(orders) {
  const tbody = document.getElementById("skAllOrdersBody");
  if (!orders.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="text-center py-4 text-muted">No matching orders found.</td></tr>`;
    return;
  }
  tbody.innerHTML = orders
    .map(
      (o) => `
    <tr>
      <td><span class="badge bg-dark">${escapeHtml(o.token_number)}</span></td>
      <td>${escapeHtml(o.student_name)}</td>
      <td>${escapeHtml(o.document.original_filename)}</td>
      <td>${o.selected_pages_count}p×${o.copies}, ${o.color_mode.toUpperCase()}, ${o.print_side}, ${escapeHtml(o.paper_size)}</td>
      <td class="fw-semibold">${formatCurrency(o.total_amount)}</td>
      <td>${paymentBadge(o.payment ? o.payment.status : "unpaid")}</td>
      <td>${statusBadge(o.status)}</td>
      <td>${formatDateTime(o.created_at)}</td>
      <td>
        <button type="button" class="btn btn-sm btn-outline-secondary" onclick="openPdfPreview(${o.document.id}, '${escapeHtml(o.document.original_filename)}')">
          <i class="bi bi-eye"></i>
        </button>
      </td>
    </tr>`
    )
    .join("");
}

async function loadPayments() {
  try {
    const data = await apiFetch("/api/payments");
    document.getElementById("paySummaryPaid").textContent = formatCurrency(data.summary.total_paid);
    document.getElementById("paySummaryPending").textContent = data.summary.pending_verification;
    document.getElementById("paySummaryUnpaid").textContent = data.summary.unpaid;

    const tbody = document.getElementById("skPaymentsBody");
    if (!data.payments.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="text-center py-4 text-muted">No payment records yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.payments
      .map(
        (p) => `
      <tr>
        <td><span class="badge bg-dark">${escapeHtml(p.token_number)}</span></td>
        <td>${escapeHtml(p.student_name)}</td>
        <td class="fw-semibold">${formatCurrency(p.amount)}</td>
        <td><code>${escapeHtml(p.transaction_ref || "—")}</code></td>
        <td>${paymentBadge(p.status)}</td>
        <td>${statusBadge(p.order_status)}</td>
        <td>
          ${
            p.status !== "paid"
              ? `<button type="button" class="btn btn-sm btn-success me-1" onclick="verifyPayment(${p.order_id}, 'paid')">Verify Paid</button>`
              : `<span class="text-success small"><i class="bi bi-check-circle-fill"></i> Settled</span>`
          }
          ${
            p.status === "submitted"
              ? `<button type="button" class="btn btn-sm btn-outline-danger" onclick="verifyPayment(${p.order_id}, 'failed')">Reject</button>`
              : ""
          }
        </td>
      </tr>`
      )
      .join("");
  } catch (err) {
    showToast("Failed to load payments: " + err.message, "danger");
  }
}

async function changeOrderStatus(orderId, newStatus, extra = {}) {
  try {
    await apiFetch(`/api/orders/${orderId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status: newStatus, ...extra }),
    });
    showToast(`Order updated to ${newStatus}`, "success");
    await refreshAllShopkeeperData();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function adjustPriority(orderId, priority) {
  try {
    await apiFetch(`/api/orders/${orderId}/priority`, {
      method: "PATCH",
      body: JSON.stringify({ queue_priority: priority }),
    });
    await refreshAllShopkeeperData();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

async function verifyPayment(orderId, status) {
  try {
    await apiFetch(`/api/payments/order/${orderId}/verify`, {
      method: "POST",
      body: JSON.stringify({ status }),
    });
    showToast(`Payment marked as ${status}`, status === "paid" ? "success" : "warning");
    await refreshAllShopkeeperData();
  } catch (err) {
    showToast(err.message, "danger");
  }
}

function openRejectModal(orderId) {
  document.getElementById("rejectOrderId").value = orderId;
  bootstrap.Modal.getOrCreateInstance(document.getElementById("rejectOrderModal")).show();
}

function openPdfPreview(docId, filename) {
  document.getElementById("pdfPreviewTitle").textContent = filename;
  document.getElementById("pdfPreviewFrame").src = `/api/documents/${docId}/download?inline=1`;
  document.getElementById("pdfDownloadLink").href = `/api/documents/${docId}/download`;
  bootstrap.Modal.getOrCreateInstance(document.getElementById("pdfPreviewModal")).show();
}

function prefillVerify(tokenNumber) {
  document.getElementById("verifyTokenInput").value = tokenNumber;
  document.getElementById("verifyQrPayloadInput").value = "";
  document.getElementById("verifyCodeInput").value = "";
  document.getElementById("verifyErrorBox").classList.add("d-none");
  bootstrap.Modal.getOrCreateInstance(document.getElementById("verifyQrModal")).show();
}

async function refreshAllShopkeeperData() {
  await Promise.all([loadShopDashboard(), loadShopOrders(), loadPayments()]);
}

document.addEventListener("DOMContentLoaded", () => {
  refreshAllShopkeeperData();
  setInterval(refreshAllShopkeeperData, 8000);

  document.getElementById("toggleOpenBtn").addEventListener("click", async () => {
    try {
      const shop = await apiFetch("/api/shops/me/toggle-open", { method: "POST" });
      showToast(`${shop.name} is now ${shop.is_open ? "OPEN" : "CLOSED"}`, "info");
      await loadShopDashboard();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("skOrderStatusFilter").addEventListener("change", loadShopOrders);
  let searchTimer = null;
  document.getElementById("skOrderSearch").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadShopOrders, 250);
  });

  // Reject form
  document.getElementById("rejectOrderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const orderId = document.getElementById("rejectOrderId").value;
    const reason = document.getElementById("rejectReasonInput").value.trim();
    bootstrap.Modal.getInstance(document.getElementById("rejectOrderModal")).hide();
    await changeOrderStatus(orderId, "Rejected", { rejection_reason: reason, note: reason });
  });

  // Pricing form
  document.getElementById("pricingForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/shops/me/pricing", {
        method: "PUT",
        body: JSON.stringify({
          bw_single_price: document.getElementById("prBwSingle").value,
          bw_double_price: document.getElementById("prBwDouble").value,
          color_single_price: document.getElementById("prColorSingle").value,
          color_double_price: document.getElementById("prColorDouble").value,
          a4_multiplier: document.getElementById("prA4").value,
          a3_multiplier: document.getElementById("prA3").value,
          letter_multiplier: document.getElementById("prLetter").value,
          legal_multiplier: document.getElementById("prLegal").value,
          binding_fee: document.getElementById("prBinding").value,
        }),
      });
      showToast("Printing rates updated!", "success");
      await loadShopDashboard();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  // Shop profile form
  document.getElementById("shopProfileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiFetch("/api/shops/me", {
        method: "PUT",
        body: JSON.stringify({
          name: document.getElementById("spName").value.trim(),
          pages_per_minute: parseInt(document.getElementById("spPpm").value || "15", 10),
          address: document.getElementById("spAddress").value.trim(),
          campus_area: document.getElementById("spCampus").value.trim(),
          operating_hours: document.getElementById("spHours").value.trim(),
          upi_id: document.getElementById("spUpi").value.trim(),
          phone: document.getElementById("spPhone").value.trim(),
          description: document.getElementById("spDesc").value.trim(),
          supports_color: document.getElementById("spColorSupport").checked,
        }),
      });
      showToast("Shop profile updated!", "success");
      await loadShopDashboard();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  // QR Verification form
  document.getElementById("verifyCollectionForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("verifyErrorBox");
    errBox.classList.add("d-none");

    try {
      const order = await apiFetch("/api/orders/verify-collection", {
        method: "POST",
        body: JSON.stringify({
          qr_payload: document.getElementById("verifyQrPayloadInput").value.trim() || null,
          pickup_code: document.getElementById("verifyCodeInput").value.trim() || null,
          token_number: document.getElementById("verifyTokenInput").value.trim() || null,
        }),
      });
      showToast(`Verified! Order ${order.token_number} marked as Collected.`, "success");
      bootstrap.Modal.getInstance(document.getElementById("verifyQrModal")).hide();
      document.getElementById("verifyCollectionForm").reset();
      await refreshAllShopkeeperData();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  // Optional webcam QR scanner
  const scanBtn = document.getElementById("startCameraScanBtn");
  const qrRegion = document.getElementById("qrReaderRegion");
  scanBtn.addEventListener("click", async () => {
    if (typeof Html5Qrcode === "undefined") {
      showToast("Camera QR library unavailable offline. Use QR payload or 6-char code below.", "warning");
      return;
    }
    qrRegion.classList.remove("d-none");
    if (!html5QrScanner) {
      html5QrScanner = new Html5Qrcode("qrReaderRegion");
    }
    try {
      await html5QrScanner.start(
        { facingMode: "environment" },
        { fps: 10, qrbox: 220 },
        (decodedText) => {
          document.getElementById("verifyQrPayloadInput").value = decodedText;
          html5QrScanner.stop().catch(() => {});
          qrRegion.classList.add("d-none");
          showToast("QR code scanned! Click Verify & Mark Collected.", "info");
        },
        () => {}
      );
    } catch (err) {
      qrRegion.classList.add("d-none");
      showToast("Camera unavailable (" + err + "). Enter backup code instead.", "warning");
    }
  });

  document.getElementById("verifyQrModal").addEventListener("hidden.bs.modal", () => {
    if (html5QrScanner) {
      html5QrScanner.stop().catch(() => {});
      qrRegion.classList.add("d-none");
    }
  });
});
