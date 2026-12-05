function applyFilter(
    tableId,
    selectId,
    fromDateId,
    toDateId,
    customerId,
    countId,
    recordName
) {
    const selectedStatus = document.getElementById(selectId).value;
    const fromDate = document.getElementById(fromDateId).value;
    const toDate = document.getElementById(toDateId).value;
    const customerQuery = (document.getElementById(customerId).value || "")
        .trim()
        .toLowerCase();

    const message = document.getElementById("dashboard-message");

    if (Boolean(fromDate) !== Boolean(toDate)) {
        message.textContent = "Please provide both a start date and an end date.";
        return false;
    }

    if (fromDate && toDate && fromDate > toDate) {
        message.textContent = "Start date cannot be later than end date.";
        return false;
    }

    const rows = document.querySelectorAll(`#${tableId} tbody tr`);
    let visibleCount = 0;

    rows.forEach((row) => {
        const rowStatus = row.dataset.status;
        const rowDate = row.dataset.date;
        const rowCustomer = (row.dataset.customer || "").toLowerCase();

        const matchesStatus =
            selectedStatus === "all" || rowStatus === selectedStatus;
        const matchesStartDate = !fromDate || rowDate >= fromDate;
        const matchesEndDate = !toDate || rowDate <= toDate;
        const matchesCustomer =
            !customerQuery || rowCustomer.includes(customerQuery);

        const matches =
            matchesStatus &&
            matchesStartDate &&
            matchesEndDate &&
            matchesCustomer;

        row.hidden = !matches;

        if (matches) {
            visibleCount += 1;
        }
    });

    document.getElementById(countId).textContent =
        `Showing ${visibleCount} ${recordName}`;

    const customerDesc = customerQuery ? `, customer "${customerQuery}"` : "";
    message.textContent =
        `Filter applied: ${selectedStatus}${customerDesc}, ` +
        `${fromDate || "any date"} to ${toDate || "any date"}`;

    return true;
}

function resetFilter(
    tableId,
    selectId,
    fromDateId,
    toDateId,
    customerId,
    countId,
    recordName
) {
    document.getElementById(selectId).value = "all";
    document.getElementById(fromDateId).value = "";
    document.getElementById(toDateId).value = "";
    document.getElementById(customerId).value = "";

    const rows = document.querySelectorAll(`#${tableId} tbody tr`);
    rows.forEach((row) => {
        row.hidden = false;
    });

    document.getElementById(countId).textContent =
        `Showing ${rows.length} ${recordName}`;

    document.getElementById("dashboard-message").textContent =
        `${recordName.charAt(0).toUpperCase() + recordName.slice(1)} filters reset.`;
}

function applyReviewBadge(txnId, reviewData) {
    const row = document.querySelector(
        `#transactions-table tbody tr[data-txn-id="${txnId}"]`
    );
    if (!row) return;
    const cell = row.querySelector(".review-cell");
    if (!cell) return;

    cell.textContent = "";
    const badge = document.createElement("span");
    badge.className = "status status-flagged";
    badge.textContent = `flagged: ${reviewData.review_note}`;
    cell.appendChild(badge);
    row.dataset.reviewStatus = "flagged";
}

async function loadReviews() {
    try {
        const res = await fetch("/mock-operations/api/reviews");
        if (!res.ok) return;
        const data = await res.json();
        Object.entries(data).forEach(([txnId, reviewData]) => {
            applyReviewBadge(txnId, reviewData);
        });
    } catch {
        // Ignore when opened directly via static file server without API.
    }
}

async function submitReviewFlag() {
    const txnId = document.getElementById("review-txn-id").value.trim().toUpperCase();
    const note = document.getElementById("review-note").value.trim();
    const message = document.getElementById("dashboard-message");

    if (!txnId || !note) {
        message.textContent = "Provide both Transaction ID and review note.";
        return;
    }

    try {
        const res = await fetch("/mock-operations/api/reviews", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ transaction_id: txnId, review_note: note }),
        });

        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            message.textContent = err.detail || "Unable to flag transaction.";
            return;
        }

        const saved = await res.json();
        applyReviewBadge(txnId, saved);
        message.textContent = `Transaction ${txnId} flagged for review.`;
    } catch {
        message.textContent = "Unable to connect to review persistence endpoint.";
    }
}

document.addEventListener("DOMContentLoaded", () => {
    loadReviews();

    document
        .getElementById("filter-transactions")
        .addEventListener("click", () => {
            applyFilter(
                "transactions-table",
                "transaction-status",
                "transaction-date-from",
                "transaction-date-to",
                "transaction-customer",
                "transaction-count",
                "transactions"
            );
        });

    document
        .getElementById("filter-orders")
        .addEventListener("click", () => {
            applyFilter(
                "orders-table",
                "order-status",
                "order-date-from",
                "order-date-to",
                "order-customer",
                "order-count",
                "orders"
            );
        });

    document
        .getElementById("reset-transactions")
        .addEventListener("click", () => {
            resetFilter(
                "transactions-table",
                "transaction-status",
                "transaction-date-from",
                "transaction-date-to",
                "transaction-customer",
                "transaction-count",
                "transactions"
            );
        });

    document
        .getElementById("reset-orders")
        .addEventListener("click", () => {
            resetFilter(
                "orders-table",
                "order-status",
                "order-date-from",
                "order-date-to",
                "order-customer",
                "order-count",
                "orders"
            );
        });

    document
        .getElementById("submit-review")
        .addEventListener("click", submitReviewFlag);
});
