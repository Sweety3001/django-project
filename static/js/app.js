/**
 * Global UI helpers for nawi_reports:
 * - Sidebar desktop collapse persistence (localStorage inside try/catch)
 * - Dark / light theme toggle persistence
 * - Keyboard shortcuts: "/", "n", "g" then "r"
 * - Bootstrap popovers & auto-dismissing flash toasts (~5s; errors stay sticky)
 * - Submit spinner + double-POST guard & modal confirmation via [data-confirm]
 */
(function () {
    "use strict";

    function isDarkActive() {
        const explicit = document.documentElement.getAttribute("data-theme");
        if (explicit === "dark") return true;
        if (explicit === "light") return false;
        return Boolean(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    }

    function syncThemeIcons() {
        const sun = document.getElementById("themeIconSun");
        const moon = document.getElementById("themeIconMoon");
        const dark = isDarkActive();
        if (sun) sun.classList.toggle("d-none", dark);
        if (moon) moon.classList.toggle("d-none", !dark);
    }

    document.addEventListener("DOMContentLoaded", function () {
        // 1. Sidebar collapse toggle
        const collapseBtn = document.getElementById("sidebarCollapseBtn");
        if (collapseBtn) {
            collapseBtn.addEventListener("click", function () {
                const collapsed = document.body.classList.toggle("sidebar-collapsed");
                try {
                    localStorage.setItem("nawi_sidebar_collapsed", collapsed ? "1" : "0");
                } catch (_e) {}
            });
        }

        // 2. Dark / light toggle
        syncThemeIcons();
        const themeBtn = document.getElementById("themeToggleBtn");
        if (themeBtn) {
            themeBtn.addEventListener("click", function () {
                const next = isDarkActive() ? "light" : "dark";
                document.documentElement.setAttribute("data-theme", next);
                try {
                    localStorage.setItem("nawi_theme", next);
                } catch (_e) {}
                syncThemeIcons();
            });
        }

        // 3. Shortcut help popover
        const helpBtn = document.getElementById("shortcutsHelpBtn");
        if (helpBtn && window.bootstrap && window.bootstrap.Popover) {
            new window.bootstrap.Popover(helpBtn, { trigger: "click", sanitize: false });
        }

        // 4. Toast notifications (auto-dismiss non-error toasts in 5s)
        document.querySelectorAll('[data-nawi-toast="true"]').forEach(function (toastEl) {
            const autoHide = toastEl.getAttribute("data-nawi-toast-auto") !== "false";
            if (window.bootstrap && window.bootstrap.Toast) {
                const toast = new window.bootstrap.Toast(toastEl, { autohide: autoHide, delay: 5000 });
                toast.show();
            } else if (autoHide) {
                window.setTimeout(function () {
                    toastEl.classList.remove("show");
                }, 5000);
            }
        });
    });

    // 5. Keyboard shortcuts ("/", "n", "g" then "r")
    let lastKey = "";
    let lastKeyTime = 0;

    document.addEventListener("keydown", function (event) {
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        const active = document.activeElement;
        if (active && (
            active.tagName === "INPUT" ||
            active.tagName === "TEXTAREA" ||
            active.tagName === "SELECT" ||
            active.isContentEditable
        )) {
            return;
        }

        const key = event.key.toLowerCase();
        const now = Date.now();

        if (key === "/") {
            const search = document.getElementById("globalSearchInput");
            if (search) {
                event.preventDefault();
                search.focus();
                search.select();
            }
            return;
        }

        if (lastKey === "g" && key === "r" && now - lastKeyTime < 900) {
            const reportsLink = document.querySelector("[data-shortcut-reports]");
            if (reportsLink) {
                event.preventDefault();
                window.location.href = reportsLink.getAttribute("href");
            }
            lastKey = "";
            return;
        }

        if (key === "g") {
            lastKey = "g";
            lastKeyTime = now;
            return;
        }

        if (key === "n") {
            const newLink = document.querySelector("[data-shortcut-new]");
            if (newLink) {
                event.preventDefault();
                window.location.href = newLink.getAttribute("href");
            }
        }
        lastKey = "";
    });

    // 6. Modal confirmation helper for destructive actions + double-submit spinner guard
    let pendingConfirmedForm = null;

    function showConfirmModal(message, onAccept) {
        const modalEl = document.getElementById("nawiConfirmModal");
        const bodyEl = document.getElementById("nawiConfirmBody");
        const acceptBtn = document.getElementById("nawiConfirmAccept");
        if (modalEl && bodyEl && acceptBtn && window.bootstrap && window.bootstrap.Modal) {
            bodyEl.textContent = message;
            const modal = window.bootstrap.Modal.getOrCreateInstance(modalEl);
            const handler = function () {
                acceptBtn.removeEventListener("click", handler);
                modal.hide();
                onAccept();
            };
            acceptBtn.addEventListener("click", handler);
            modal.show();
            return;
        }
        if (window.confirm(message)) {
            onAccept();
        }
    }

    document.addEventListener("submit", function (event) {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        if ((form.method || "get").toLowerCase() !== "post") return;
        if (form.dataset.allowResubmit === "true") return;

        const submitter = event.submitter;
        const confirmMsg = (submitter && submitter.dataset.confirm) || form.dataset.confirm;
        if (confirmMsg && form.dataset.confirmed !== "true") {
            event.preventDefault();
            pendingConfirmedForm = form;
            showConfirmModal(confirmMsg, function () {
                if (!pendingConfirmedForm) return;
                pendingConfirmedForm.dataset.confirmed = "true";
                if (submitter && typeof pendingConfirmedForm.requestSubmit === "function") {
                    pendingConfirmedForm.requestSubmit(submitter);
                } else {
                    pendingConfirmedForm.submit();
                }
            });
            return;
        }

        if (form.dataset.submitting === "true") {
            event.preventDefault();
            return;
        }
        form.dataset.submitting = "true";
        form.dataset.submitted = "true";

        window.setTimeout(function () {
            if (submitter && submitter instanceof HTMLElement && !submitter.querySelector(".spinner-border")) {
                const spin = document.createElement("span");
                spin.className = "spinner-border spinner-border-sm me-1";
                spin.setAttribute("role", "status");
                spin.setAttribute("aria-hidden", "true");
                submitter.prepend(spin);
            }
            form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach(function (btn) {
                btn.disabled = true;
            });
        }, 0);
    });

    window.nawiShowConfirmModal = showConfirmModal;
})();
