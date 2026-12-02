/**
 * Shared dynamic formset & live OIML R 76-1 preview helper for Steps 1-6.
 */
(function () {
    "use strict";

    function getCookie(name) {
        const value = `; ${document.cookie}`;
        const parts = value.split(`; ${name}=`);
        if (parts.length === 2) return parts.pop().split(";").shift();
        return "";
    }

    function badgeHtml(status) {
        if (status === "PASS") return '<span class="nawi-badge nawi-badge-pass">Pass</span>';
        if (status === "FAIL") return '<span class="nawi-badge nawi-badge-fail">Fail</span>';
        if (status === "INCOMPLETE") return '<span class="nawi-badge nawi-badge-warn">Incomplete</span>';
        if (status === "NA" || status === "N/A") return '<span class="nawi-badge nawi-badge-muted">N/A</span>';
        if (status === "ERROR") return '<span class="nawi-badge nawi-badge-warn">Error</span>';
        return '<span class="nawi-badge nawi-badge-muted">-</span>';
    }

    window.initDynamicFormset = function (prefix, tableBodyId, templateId, addBtnId, onChanged) {
        const tbody = document.getElementById(tableBodyId);
        const tpl = document.getElementById(templateId);
        const addBtn = document.getElementById(addBtnId);
        const totalInput = document.getElementById(`id_${prefix}-TOTAL_FORMS`);
        if (!tbody || !tpl || !addBtn || !totalInput) return;

        addBtn.addEventListener("click", function () {
            const idx = parseInt(totalInput.value, 10);
            const html = tpl.innerHTML.replaceAll("__prefix__", String(idx));
            const temp = document.createElement("tbody");
            temp.innerHTML = html.trim();
            const newRow = temp.firstElementChild;
            if (newRow) {
                tbody.appendChild(newRow);
                totalInput.value = String(idx + 1);
                if (typeof onChanged === "function") onChanged();
            }
        });
    };

    window.bindLivePreview = function (containerEl, previewUrl, collectPayload, renderResponse) {
        if (!containerEl || !previewUrl) return;
        let timer = null;

        async function runPreview() {
            const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value || getCookie("csrftoken");
            try {
                const resp = await fetch(previewUrl, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrf,
                    },
                    body: JSON.stringify(collectPayload()),
                });
                if (!resp.ok) return;
                const data = await resp.json();
                renderResponse(data, badgeHtml);
            } catch (_err) {
                // Silent fallback; server validation still runs on submit
            }
        }

        function schedule() {
            clearTimeout(timer);
            timer = setTimeout(runPreview, 180);
        }

        containerEl.addEventListener("input", schedule);
        containerEl.addEventListener("change", schedule);
        runPreview();
        return schedule;
    };
})();
