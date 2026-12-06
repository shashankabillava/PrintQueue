// Student Dashboard Controller

let allShops = [];
let selectedShop = null;
let uploadedDocument = null;
let currentUpiOrderId = null;

const ORDER_STEPS = ["Pending", "Accepted", "Processing", "Ready for Pickup", "Collected"];

function renderOrderStepper(status) {
  if (status === "Rejected" || status === "Cancelled") {
    return `<div class="alert alert-danger py-2 px-3 small mb-0 mt-2">Order <strong>${escapeHtml(status)}</strong></div>`;
  }
  const idx = ORDER_STEPS.indexOf(status);
  return `
    <div class="order-stepper">
      ${ORDER_STEPS.map((st, i) => {
        const cls = i < idx ? "done" : i === idx ? "active" : "";
        const icon = i < idx ? '<i class="bi bi-check"></i>' : String(i + 1);
        return `
          <div class="step-item ${cls}">
            <span class="step-dot">${icon}</span>
            <span class="step-label">${escapeHtml(st)}</span>
          </div>`;
      }).join("")}
    </div>`;
}

async function loadShops(search = "") {
  try {
    const qs = search ? `?search=${encodeURIComponent(search)}` : "";
    allShops = await apiFetch(`/api/shops${qs}`);
    if (selectedShop) {
      const updated = allShops.find((s) => s.id === selectedShop.id);
      if (updated) selectedShop = updated;
    } else if (allShops.length > 0) {
      const firstOpen = allShops.find((s) => s.is_open);
      if (firstOpen) selectShop(firstOpen.id, false);
    }
    renderShopsGrid();
  } catch (err) {
    showToast("Failed to load printing shops: " + err.message, "danger");
  }
}

function renderShopsGrid() {
  const grid = document.getElementById("studentShopsGrid");
  if (!allShops.length) {
    grid.innerHTML = `<div class="col-12 text-muted small">No printing shops found.</div>`;
    return;
  }
  grid.innerHTML = allShops
    .map((shop) => {
      const isSelected = selectedShop && selectedShop.id === shop.id;
      const p = shop.pricing || {};
      return `
      <div class="col-md-6">
        <div class="shop-select-card p-3 h-100 ${isSelected ? "selected" : ""} ${shop.is_open ? "" : "opacity-75"}"
             onclick="selectShop(${shop.id}, true)">
          <div class="d-flex justify-content-between align-items-start mb-1">
            <span class="badge bg-primary-subtle text-primary">${escapeHtml(shop.code)}</span>
            <span class="badge ${shop.is_open ? "bg-success-subtle text-success" : "bg-danger-subtle text-danger"}">
              ${shop.is_open ? "Open" : "Closed"}
            </span>
          </div>
          <h6 class="fw-bold mb-1">${escapeHtml(shop.name)}</h6>
          <div class="small text-muted mb-2"><i class="bi bi-geo-alt me-1"></i>${escapeHtml(shop.address)}</div>
          <div class="d-flex justify-content-between small border-top pt-2">
            <span>B&amp;W ₹${Number(p.bw_single_price || 2).toFixed(2)} | Color ₹${Number(p.color_single_price || 10).toFixed(2)}</span>
            <span class="fw-semibold text-primary">Queue: ${shop.active_queue_count} (${shop.estimated_wait_minutes}m)</span>
          </div>
        </div>
      </div>`;
    })
    .join("");
}

function selectShop(shopId, recalculate = true) {
  const shop = allShops.find((s) => s.id === shopId);
  if (!shop) return;
  if (!shop.is_open) {
    showToast(`${shop.name} is currently closed.`, "warning");
  }
  selectedShop = shop;

  const colorOpt = document.getElementById("optColor");
  if (!shop.supports_color) {
    document.getElementById("optBW").checked = true;
    colorOpt.disabled = true;
  } else {
    colorOpt.disabled = false;
  }

  document.getElementById("summaryShopName").textContent = shop.name;
  document.getElementById("summaryShopWait").textContent = `${shop.active_queue_count} ahead (~${shop.estimated_wait_minutes} min)`;
  renderShopsGrid();
  if (recalculate) recalculateEstimate();
}

function countSelectedPages(rangeStr, totalPages) {
  const cleaned = (rangeStr || "all").trim().toLowerCase();
  if (!cleaned || cleaned === "all") return totalPages;
  const set = new Set();
  for (const part of cleaned.split(",")) {
    const p = part.trim();
    if (!p) continue;
    if (p.includes("-")) {
      const [a, b] = p.split("-").map(Number);
      if (!Number.isInteger(a) || !Number.isInteger(b) || a < 1 || b > totalPages || a > b) return null;
      for (let i = a; i <= b; i++) set.add(i);
    } else {
      const n = Number(p);
      if (!Number.isInteger(n) || n < 1 || n > totalPages) return null;
      set.add(n);
    }
  }
  return set.size > 0 ? set.size : null;
}

async function handlePdfUpload(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    showToast("Please select a valid PDF (.pdf) file.", "danger");
    return;
  }

  const dropzone = document.getElementById("pdfDropzone");
  dropzone.innerHTML = `<div class="spinner-border text-primary spinner-border-sm me-2"></div> Analyzing PDF &amp; counting pages...`;

  const formData = new FormData();
  formData.append("file", file);

  try {
    uploadedDocument = await apiFetch("/api/documents/upload", {
      method: "POST",
      body: formData,
    });

    dropzone.classList.add("d-none");
    const card = document.getElementById("uploadedDocCard");
    card.classList.remove("d-none");
    document.getElementById("uploadedDocName").textContent = uploadedDocument.original_filename;
    document.getElementById("uploadedDocPages").textContent = `${uploadedDocument.page_count} page(s)`;
    document.getElementById("uploadedDocSize").textContent = `(${(uploadedDocument.file_size_bytes / 1024).toFixed(1)} KB)`;
    document.getElementById("summaryDocName").textContent = uploadedDocument.original_filename;

    showToast(`Uploaded ${uploadedDocument.original_filename} (${uploadedDocument.page_count} pages)`, "success");
    await recalculateEstimate();
  } catch (err) {
    resetPdfUploadUI();
    showToast("PDF Upload failed: " + err.message, "danger");
  }
}

function resetPdfUploadUI() {
  uploadedDocument = null;
  document.getElementById("pdfFileInput").value = "";
  const dropzone = document.getElementById("pdfDropzone");
  dropzone.classList.remove("d-none");
  dropzone.innerHTML = `
    <div class="fs-2 text-primary mb-2"><i class="bi bi-file-earmark-arrow-up"></i></div>
    <div class="fw-semibold">Click to browse or drag &amp; drop a PDF here</div>
    <div class="small text-muted mt-1">Max size 25 MB • Page count is detected automatically</div>`;
  document.getElementById("uploadedDocCard").classList.add("d-none");
  document.getElementById("summaryDocName").textContent = "No PDF uploaded";
  recalculateEstimate();
}

async function recalculateEstimate() {
  const errBox = document.getElementById("orderFormError");
  const placeBtn = document.getElementById("placeOrderBtn");
  errBox.classList.add("d-none");

  if (!selectedShop || !uploadedDocument) {
    placeBtn.disabled = true;
    document.getElementById("summaryPagesCopies").textContent = "—";
    document.getElementById("summaryUnitRate").textContent = "₹0.00";
    document.getElementById("summarySubtotal").textContent = "₹0.00";
    document.getElementById("summaryBinding").textContent = "₹0.00";
    document.getElementById("summaryTotal").textContent = "₹0.00";
    return;
  }

  const pageRange = document.getElementById("optPageRange").value.trim() || "all";
  const selectedPages = countSelectedPages(pageRange, uploadedDocument.page_count);
  if (!selectedPages) {
    errBox.textContent = `Invalid page range for a ${uploadedDocument.page_count}-page PDF (use "all" or e.g. "1-${uploadedDocument.page_count}").`;
    errBox.classList.remove("d-none");
    placeBtn.disabled = true;
    return;
  }

  const colorMode = document.querySelector('input[name="colorMode"]:checked').value;
  const printSide = document.querySelector('input[name="printSide"]:checked').value;
  const paperSize = document.getElementById("optPaperSize").value;
  const copies = Math.max(1, parseInt(document.getElementById("optCopies").value || "1", 10));
  const binding = document.getElementById("optBinding").checked;

  document.getElementById("summaryPagesCopies").textContent = `${selectedPages} p × ${copies}`;

  try {
    const est = await apiFetch(`/api/shops/${selectedShop.id}/calculate-price`, {
      method: "POST",
      body: JSON.stringify({
        page_count: selectedPages,
        color_mode: colorMode,
        print_side: printSide,
        paper_size: paperSize,
        copies,
        binding,
      }),
    });
    document.getElementById("summaryUnitRate").textContent = formatCurrency(est.unit_page_price);
    document.getElementById("summarySubtotal").textContent = formatCurrency(est.print_subtotal);
    document.getElementById("summaryBinding").textContent = formatCurrency(est.binding_fee);
    document.getElementById("summaryTotal").textContent = formatCurrency(est.total_amount);
    placeBtn.disabled = !selectedShop.is_open;
    if (!selectedShop.is_open) {
      errBox.textContent = `${selectedShop.name} is currently closed. Please choose an open shop.`;
      errBox.classList.remove("d-none");
    }
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("d-none");
    placeBtn.disabled = true;
  }
}

async function placeOrder() {
  const errBox = document.getElementById("orderFormError");
  const btn = document.getElementById("placeOrderBtn");
  errBox.classList.add("d-none");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner-border spinner-border-sm me-2"></span>Placing order...`;

  try {
    const order = await apiFetch("/api/orders", {
      method: "POST",
      body: JSON.stringify({
        shop_id: selectedShop.id,
        document_id: uploadedDocument.id,
        color_mode: document.querySelector('input[name="colorMode"]:checked').value,
        print_side: document.querySelector('input[name="printSide"]:checked').value,
        paper_size: document.getElementById("optPaperSize").value,
        copies: Math.max(1, parseInt(document.getElementById("optCopies").value || "1", 10)),
        page_range: document.getElementById("optPageRange").value.trim() || "all",
        binding: document.getElementById("optBinding").checked,
        special_instructions: document.getElementById("optInstructions").value.trim(),
      }),
    });

    showToast(`Order placed! Token: ${order.token_number}`, "success");
    resetPdfUploadUI();
    document.getElementById("optInstructions").value = "";
    document.getElementById("optBinding").checked = false;
    await Promise.all([loadOrders(), loadShops()]);

    // Switch to Active Orders tab and prompt UPI payment
    bootstrap.Tab.getOrCreateInstance(document.getElementById("activeTabBtn")).show();
    openUpiModal(order.id);
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("d-none");
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i class="bi bi-check2-circle me-1"></i>Place Print Order`;
  }
}

async function loadOrders() {
  try {
    const [activeOrders, historyOrders] = await Promise.all([
      apiFetch("/api/orders?scope=active"),
      apiFetch("/api/orders?scope=history"),
    ]);

    document.getElementById("activeOrdersCountBadge").textContent = String(activeOrders.length);
    renderActiveOrders(activeOrders);
    renderHistoryOrders(historyOrders);
  } catch (err) {
    showToast("Failed to load orders: " + err.message, "danger");
  }
}

function renderActiveOrders(orders) {
  const container = document.getElementById("activeOrdersList");
  if (!orders.length) {
    container.innerHTML = `
      <div class="col-12">
        <div class="pq-card p-5 text-center text-muted">
          <i class="bi bi-inbox fs-1 d-block mb-2"></i>
          You have no active print orders right now. Upload a PDF to get started!
        </div>
      </div>`;
    return;
  }

  container.innerHTML = orders
    .map((o) => {
      const payStatus = o.payment ? o.payment.status : "unpaid";
      const canPay = payStatus === "unpaid" || payStatus === "failed";
      const readyAlert =
        o.status === "Ready for Pickup"
          ? `<div class="alert alert-success py-2 px-3 small mb-3 d-flex justify-content-between align-items-center">
               <span><i class="bi bi-check-circle-fill me-1"></i><strong>Ready for Pickup!</strong> Show QR Pass (Code: <code>${escapeHtml(o.pickup_code)}</code>)</span>
               <button type="button" class="btn btn-sm btn-success" onclick="openPickupQrModal(${o.id})">Show QR Pass</button>
             </div>`
          : "";

      return `
      <div class="col-12">
        <div class="pq-card p-4">
          ${readyAlert}
          <div class="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-2">
            <div class="d-flex flex-wrap align-items-center gap-2">
              <span class="token-pill">${escapeHtml(o.token_number)}</span>
              ${statusBadge(o.status)}
              ${paymentBadge(payStatus)}
              ${o.queue_position ? `<span class="badge bg-light text-dark border">Queue #${o.queue_position}</span>` : ""}
            </div>
            <div class="text-end">
              <div class="fw-bold fs-5 text-primary">${formatCurrency(o.total_amount)}</div>
              <div class="small text-muted">${formatDateTime(o.created_at)}</div>
            </div>
          </div>

          <div class="row g-2 small text-muted mb-2">
            <div class="col-md-4"><strong class="text-dark">${escapeHtml(o.shop_name)}</strong><br/>${escapeHtml(o.shop_address)}</div>
            <div class="col-md-5">
              <strong class="text-dark"><i class="bi bi-file-earmark-pdf me-1"></i>${escapeHtml(o.document.original_filename)}</strong><br/>
              ${o.selected_pages_count}p × ${o.copies} copies • ${o.color_mode === "color" ? "Color" : "B&W"} • ${o.print_side}-sided • ${escapeHtml(o.paper_size)} ${o.binding ? "• Spiral Bound" : ""}
            </div>
            <div class="col-md-3 text-md-end">
              <span>Est. Completion:</span><br/>
              <strong class="text-dark">${o.status === "Ready for Pickup" ? "Ready Now" : `~${o.estimated_minutes} min`}</strong>
            </div>
          </div>

          ${renderOrderStepper(o.status)}

          <div class="d-flex flex-wrap gap-2 mt-3 pt-2 border-top">
            ${canPay ? `<button type="button" class="btn btn-sm btn-primary" onclick="openUpiModal(${o.id})"><i class="bi bi-wallet2 me-1"></i>Pay via UPI</button>` : ""}
            <button type="button" class="btn btn-sm btn-outline-success" onclick="openPickupQrModal(${o.id})"><i class="bi bi-qr-code me-1"></i>Pickup QR Pass</button>
            <a href="/api/documents/${o.document.id}/download?inline=1" target="_blank" class="btn btn-sm btn-outline-secondary"><i class="bi bi-file-pdf me-1"></i>View PDF</a>
            <a href="/track?token=${encodeURIComponent(o.token_number)}" class="btn btn-sm btn-outline-secondary"><i class="bi bi-broadcast me-1"></i>Live Tracker</a>
            ${o.status === "Pending" ? `<button type="button" class="btn btn-sm btn-outline-danger ms-auto" onclick="cancelStudentOrder(${o.id})">Cancel Order</button>` : ""}
          </div>
        </div>
      </div>`;
    })
    .join("");
}

function renderHistoryOrders(orders) {
  const tbody = document.getElementById("historyOrdersBody");
  if (!orders.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="text-center py-4 text-muted">No completed or past orders yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = orders
    .map(
      (o) => `
    <tr>
      <td><span class="badge bg-dark">${escapeHtml(o.token_number)}</span></td>
      <td>${escapeHtml(o.document.original_filename)}</td>
      <td>${escapeHtml(o.shop_name)}</td>
      <td>${o.selected_pages_count}p×${o.copies}, ${o.color_mode.toUpperCase()}, ${o.print_side}, ${escapeHtml(o.paper_size)}</td>
      <td class="fw-semibold">${formatCurrency(o.total_amount)}</td>
      <td>${paymentBadge(o.payment ? o.payment.status : "unpaid")}</td>
      <td>${statusBadge(o.status)}</td>
      <td>${formatDateTime(o.created_at)}</td>
      <td>
        <a href="/api/documents/${o.document.id}/download" class="btn btn-sm btn-outline-secondary">
          <i class="bi bi-download"></i>
        </a>
      </td>
    </tr>`
    )
    .join("");
}

async function openUpiModal(orderId) {
  currentUpiOrderId = orderId;
  try {
    const data = await apiFetch(`/api/payments/order/${orderId}`);
    document.getElementById("upiModalToken").textContent = data.token_number;
    document.getElementById("upiModalShopName").textContent = data.shop_name;
    document.getElementById("upiModalAmount").textContent = formatCurrency(data.payment.amount);
    document.getElementById("upiModalUpiId").textContent = data.payment.upi_id;
    document.getElementById("upiModalQrImg").src = data.upi_qr_data_url;
    document.getElementById("upiDeepLinkBtn").href = data.payment.upi_uri;
    document.getElementById("utrInput").value = data.payment.transaction_ref || "";
    bootstrap.Modal.getOrCreateInstance(document.getElementById("upiPayModal")).show();
  } catch (err) {
    showToast("Could not load UPI details: " + err.message, "danger");
  }
}

async function openPickupQrModal(orderId) {
  try {
    const data = await apiFetch(`/api/orders/${orderId}/pickup-qr`);
    document.getElementById("qrPassToken").textContent = data.token_number;
    document.getElementById("qrPassImg").src = data.qr_data_url;
    document.getElementById("qrPassCode").textContent = data.pickup_code;
    document.getElementById("qrPassStatusNote").textContent =
      data.status === "Ready for Pickup"
        ? "Status: Ready for Pickup — present this at the counter."
        : `Current Status: ${data.status}. QR verification activates once Ready for Pickup.`;
    bootstrap.Modal.getOrCreateInstance(document.getElementById("pickupQrModal")).show();
  } catch (err) {
    showToast("Could not load QR pass: " + err.message, "danger");
  }
}

async function cancelStudentOrder(orderId) {
  if (!confirm("Are you sure you want to cancel this pending print order?")) return;
  try {
    await apiFetch(`/api/orders/${orderId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status: "Cancelled", note: "Cancelled by student." }),
    });
    showToast("Order cancelled.", "info");
    await Promise.all([loadOrders(), loadShops()]);
  } catch (err) {
    showToast(err.message, "danger");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadShops();
  loadOrders();
  setInterval(() => {
    loadOrders();
    loadShops(document.getElementById("shopSearchInput").value.trim());
  }, 8000);

  // Shop search
  let searchTimer = null;
  document.getElementById("shopSearchInput").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadShops(e.target.value.trim()), 250);
  });

  // PDF Dropzone handlers
  const dropzone = document.getElementById("pdfDropzone");
  const fileInput = document.getElementById("pdfFileInput");
  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => handlePdfUpload(e.target.files[0]));
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) handlePdfUpload(e.dataTransfer.files[0]);
  });
  document.getElementById("changePdfBtn").addEventListener("click", resetPdfUploadUI);

  // Dynamic price recalculation listeners
  ["optPaperSize", "optCopies", "optPageRange", "optBinding"].forEach((id) => {
    document.getElementById(id).addEventListener("input", recalculateEstimate);
    document.getElementById(id).addEventListener("change", recalculateEstimate);
  });
  document.querySelectorAll('input[name="colorMode"], input[name="printSide"]').forEach((el) => {
    el.addEventListener("change", recalculateEstimate);
  });

  document.getElementById("placeOrderBtn").addEventListener("click", placeOrder);

  // Submit UTR reference
  document.getElementById("submitUtrForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!currentUpiOrderId) return;
    const ref = document.getElementById("utrInput").value.trim();
    try {
      await apiFetch(`/api/payments/order/${currentUpiOrderId}/submit-upi`, {
        method: "POST",
        body: JSON.stringify({ transaction_ref: ref }),
      });
      showToast("UPI reference submitted for shopkeeper verification.", "success");
      bootstrap.Modal.getInstance(document.getElementById("upiPayModal")).hide();
      loadOrders();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  // Simulate instant UPI payment (dev/demo)
  document.getElementById("simulateUpiBtn").addEventListener("click", async () => {
    if (!currentUpiOrderId) return;
    try {
      await apiFetch(`/api/payments/order/${currentUpiOrderId}/simulate-upi`, { method: "POST" });
      showToast("UPI Payment completed!", "success");
      bootstrap.Modal.getInstance(document.getElementById("upiPayModal")).hide();
      loadOrders();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });
});
