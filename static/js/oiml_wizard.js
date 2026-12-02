/**
 * Shared dynamic formset, live OIML R 76-1 preview, Enter-key cell navigation,
 * row progress counter, and unsaved-changes guard for the NAWI wizard.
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

    window.isWizardRowDeleted = function (tr) {
        const del = tr.querySelector("[name$='-DELETE']");
        return Boolean(del && del.checked) || tr.classList.contains("d-none");
    };

    window.applyRowVerdict = function (tr, status) {
        if (!tr) return;
        tr.classList.remove("row-pass", "row-fail", "row-incomplete");
        if (status === "PASS") tr.classList.add("row-pass");
        else if (status === "FAIL") tr.classList.add("row-fail");
        else if (status === "ERROR" || status === "INCOMPLETE") tr.classList.add("row-incomplete");
    };

    function bindEnterNavigation(tbody) {
        if (!tbody || tbody.dataset.enterNavBound === "true") return;
        tbody.dataset.enterNavBound = "true";
        tbody.addEventListener("keydown", function (event) {
            if (event.key !== "Enter") return;
            const target = event.target;
            if (!(target instanceof HTMLElement)) return;
            if (target.tagName !== "INPUT" && target.tagName !== "SELECT") return;
            event.preventDefault();
            const inputs = Array.from(
                tbody.querySelectorAll("tr:not(.d-none) input:not([type='hidden']):not([type='checkbox']):not(:disabled), tr:not(.d-none) select:not(:disabled)")
            );
            const idx = inputs.indexOf(target);
            if (idx >= 0 && idx + 1 < inputs.length) {
                inputs[idx + 1].focus();
                if (typeof inputs[idx + 1].select === "function") {
                    inputs[idx + 1].select();
                }
            }
        });
    }

    window.initDynamicFormset = function (prefix, tableBodyId, templateId, addBtnId, onChanged) {
        const tbody = document.getElementById(tableBodyId);
        const tpl = document.getElementById(templateId);
        const addBtn = document.getElementById(addBtnId);
        const totalInput = document.getElementById(`id_${prefix}-TOTAL_FORMS`);
        if (!tbody || !tpl || !addBtn || !totalInput) return;

        bindEnterNavigation(tbody);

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
                const firstInput = newRow.querySelector("input:not([type='hidden']):not([type='checkbox']), select");
                if (firstInput) firstInput.focus();
            }
        });

        tbody.addEventListener("click", function (event) {
            const btn = event.target.closest("[data-remove-row]");
            if (!btn) return;
            const tr = btn.closest("tr");
            if (!tr) return;
            const del = tr.querySelector("[name$='-DELETE']");
            if (del) {
                del.checked = true;
            }
            tr.classList.add("d-none");
            if (typeof onChanged === "function") onChanged();
        });
    };

    window.bindProgressCounter = function (tbodyId, counterId, filledSelector, noun) {
        const tbody = document.getElementById(tbodyId);
        const counter = document.getElementById(counterId);
        if (!tbody || !counter) return function () {};
        const unitNoun = noun || "rows";

        function update() {
            const rows = Array.from(tbody.querySelectorAll("tr")).filter(function (tr) {
                return !window.isWizardRowDeleted(tr);
            });
            const entered = rows.filter(function (tr) {
                const el = tr.querySelector(filledSelector);
                return el && String(el.value || "").trim() !== "";
            }).length;
            counter.textContent = `${entered} of ${rows.length} ${unitNoun} entered`;
        }

        tbody.addEventListener("input", update);
        tbody.addEventListener("change", update);
        update();
        return update;
    };

    window.bindWizardDirtyGuard = function (formEl) {
        if (!formEl || formEl.dataset.dirtyGuardBound === "true") return;
        formEl.dataset.dirtyGuardBound = "true";
        let isDirty = false;
        const markDirty = function (event) {
            if (event.isTrusted) isDirty = true;
        };
        formEl.addEventListener("input", markDirty);
        formEl.addEventListener("change", markDirty);
        formEl.addEventListener("submit", function () {
            isDirty = false;
        });
        window.addEventListener("beforeunload", function (event) {
            if (isDirty && formEl.dataset.submitted !== "true") {
                event.preventDefault();
                event.returnValue = "";
            }
        });
    };

    window.bindLivePreview = function (containerEl, previewUrl, collectPayload, renderResponse) {
        if (!containerEl || !previewUrl) return;
        window.bindWizardDirtyGuard(containerEl);
        let timer = null;

        function showLoadingSkeletons() {
            containerEl.querySelectorAll(".live-status").forEach(function (el) {
                const tr = el.closest("tr");
                if (tr && !window.isWizardRowDeleted(tr)) {
                    el.innerHTML = '<span class="nawi-skeleton" aria-hidden="true"></span>';
                }
            });
        }

        async function runPreview() {
            const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value || getCookie("csrftoken");
            showLoadingSkeletons();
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
