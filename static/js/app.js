/**
 * Global UI helpers for nawi_reports:
 * - Prevent double-POST submissions while preserving clicked submitter name/value
 * - Optional confirmation dialogs via [data-confirm]
 */
(function () {
    "use strict";

    document.addEventListener("submit", function (event) {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        if ((form.method || "get").toLowerCase() !== "post") return;
        if (form.dataset.allowResubmit === "true") return;

        const submitter = event.submitter;
        if (submitter && submitter.dataset.confirm) {
            if (!window.confirm(submitter.dataset.confirm)) {
                event.preventDefault();
                return;
            }
        } else if (form.dataset.confirm) {
            if (!window.confirm(form.dataset.confirm)) {
                event.preventDefault();
                return;
            }
        }

        if (form.dataset.submitting === "true") {
            event.preventDefault();
            return;
        }
        form.dataset.submitting = "true";

        // Clear dirty-form tracking if present so submit navigates smoothly
        form.dataset.submitted = "true";

        // Defer disabling slightly so the submitter button's name/value are still included in POST
        window.setTimeout(function () {
            const buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
            buttons.forEach(function (btn) {
                btn.disabled = true;
            });
        }, 0);
    });
})();
