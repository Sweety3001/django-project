# NAWI Test Report Generator (`nawi_reports`)

A Django 5.2 LTS web application with a pure-Python **OIML R 76-1 / R 76-2** metrological calculation engine (`oiml/`) for Non-Automatic Weighing Instrument (NAWI) type evaluation, initial verification, and in-service inspection. Designed for metrology laboratories operating on an intranet/LAN with zero runtime CDN or external font dependencies.

---

## Key Features

### Metrology Engine (`oiml/`)
Exact `Decimal`-based calculations decoupled from Django models:
- **Instrument Parameters (`oiml/parameters.py`)**: OIML R 76-1 (2006) Table 3 accuracy class verification (`Class I`, `II`, `III`, `IIII`), `n = Max / e` checks, `1/2/5 × 10^k` interval validation, `d / e` auxiliary device rules, `Min` lower bounds, and metric unit conversion (`mg`, `g`, `kg`, `t`).
- **Maximum Permissible Errors (`oiml/mpe.py`)**: Table 6 initial/type evaluation MPE bands and Clause 3.5.2 in-service MPE multiplier (`2 × MPE`).
- **Error & Changeover Calculation (`oiml/errors.py`)**: Raw error $E = I - L$, pre-rounding changeover indication $P = I + 0.5d - \Delta L$ (Clause A.4.4.3), zero-corrected net error $E_c - E_0$, and row pass/fail evaluation.
- **Test Evaluators (`oiml/evaluators.py`)**: Pure evaluation functions for Zero-Setting & Zero-Tracking (A.4.2), Weighing Performance (A.4.4), Tare (A.4.6), Eccentricity (A.4.7), Repeatability (A.4.10), Discrimination (A.4.8), and Sensitivity for non-self-indicating instruments (6.1 / A.4.9).
- **Load Schedule Proposal (`oiml/loads.py`)**: Automatic generation of 10-step ascending/descending weighing test points covering `Min`, MPE changeover steps, `1/2 Max`, and `Max` (Clause A.4.4.1).

### Test Workflow, Immutability & Sealed PDF Reports
- **7-Step Guided Wizard (`apps/tests/`)**:
  1. Instrument, applicant/manufacturer, ambient environment, and reference weight set selection (with inline expired-certificate warnings).
  2. Zero-setting accuracy (electronic/analogue `± 0.25e`) & Tare balance/net weighing checks (`± 0.5d` for mechanical digital, `± 0.25e` otherwise).
  3. Weighing performance with 10-step OIML load proposal and live `oiml/` JSON calculation preview.
  4. Eccentricity test (`1/3 Max` guidance).
  5. Repeatability test with spread vs. MPE summary per series.
  6. Discrimination test (automatically gated by indication type, mode, and `d >= 5 mg`) + optional **Step 6b Sensitivity** for non-self-indicating instruments.
  7. Session review grouping per-test verdicts (`PASS`, `FAIL`, `INCOMPLETE`, `NA`) with missing-test checklist and submission gating. (Extended endurance/disturbance tests A.5.3, A.5.4, A.4.11, and B.4 are recorded as `NA` with `"Not implemented"` remarks.)
- **Approval Gate & Separation of Duties**: Testers can only edit and submit their own `Draft` / `Changes Requested` reports; Reviewers cannot approve or reject reports they authored. `INCOMPLETE` reports cannot be submitted or approved; completed `FAIL` reports may be submitted and approved as non-conforming.
- **Canonical Snapshot & Sealed PDF (`apps/reports/pdf.py`)**: Approving a report executes inside a single atomic transaction to compute per-year report numbers (`NAWI/YYYY/NNNN`), freeze all header, instrument, reference-standard certificate snapshots, and computed test rows into `approved_snapshot` JSON, compute its SHA-256 digest (`sha256_digest`), and render an A4 PDF via ReportLab (`final_pdf`). Signal guards (`apps/reports/signals.py`) enforce immutability on approved/archived reports and child test rows.
- **Audit Trail**: Field-level history via `django-simple-history` across reports, instruments, standards, and test rows, plus explicit `AuditLog` entries for user administration actions.

### Role-Based Access Control (`apps/accounts/`)
Three application groups synchronized by `python manage.py setup_roles`:
- **Tester**: Manage instruments and applicants; create, edit, and submit own test reports.
- **Reviewer**: Read-only access to reports, instruments, and standards; approve or return (`Changes Requested`) submitted reports authored by other users.
- **Admin**: Full access to all metrology data, reference standards, organizations, and in-app user management (`/accounts/users/`) without granting `is_staff` Django `/admin` access (Django admin remains superuser-only).

### Offline-First UI & Accessibility
- **Self-Hosted Stack**: Django templates, Bootstrap 5.3.3 (`static/vendor/bootstrap/`), `crispy-bootstrap5`, vanilla JS (`static/js/app.js`, `static/js/oiml_wizard.js`), system font stack, and inline SVG icons.
- **Shared Theme & Dark Mode**: Unified CSS variables in `static/css/theme.css` powering both the standalone split-screen sign-in page (`templates/registration/login.html`, `static/css/auth.css`) and the collapsible sidebar app shell (`templates/base.html`, `static/css/app.css`), supporting `prefers-color-scheme` plus manual light/dark switching.
- **Navigation & Ergonomics**: Desktop collapsible icon rail / mobile off-canvas drawer, breadcrumbs, top-bar global search, toast notifications, destructive confirmation modal, keyboard shortcuts (`/` search, `n` new report, `g` then `r` reports list), wizard Enter-key table navigation, A4 print stylesheet, and `prefers-reduced-motion` support.

---

## Project Structure

```text
├── manage.py
├── requirements.txt
├── pyproject.toml
├── .env.example
├── nawi_reports/             # Django project settings, root URLconf, WSGI/ASGI
├── oiml/                     # Pure-Python OIML R 76-1 calculation & evaluation engine
│   ├── parameters.py
│   ├── mpe.py
│   ├── errors.py
│   ├── loads.py
│   ├── evaluators.py
│   └── tests/                # Pure unit tests for oiml/
├── apps/
│   ├── core/                 # Shared choices, permissions, validators, badges, audit log
│   ├── accounts/             # Organizations, UserProfile, RBAC role setup, user management UI
│   ├── instruments/          # Applicants/Manufacturers, Instruments, Partial Weighing Ranges
│   ├── standards/            # Calibrated OIML R 111 Reference Standard weight sets
│   ├── reports/              # TestReport workflow, auto-numbering, snapshot sealing, PDF builder
│   └── tests/                # Per-test data models, evaluation services, and 7-step wizard views
├── templates/                # Django templates (auth_base, base shell, reports, wizard, system pages)
├── static/                   # theme.css, auth.css, app.css, app.js, oiml_wizard.js, vendor Bootstrap
└── test_suite/               # Django & UI integration tests (auth, RBAC, wizard, PDF, UI, security)
```

---

## Local Setup

1. **Create and activate a virtual environment**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(Linux/macOS: `source .venv/bin/activate`)*

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   Copy `.env.example` to `.env` (`.env` is git-ignored and must never be committed):
   ```powershell
   Copy-Item .env.example .env
   ```
   Generate a random secret key and set `DJANGO_SECRET_KEY` in `.env`:
   ```bash
   python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
   ```
   Keep `DJANGO_DEBUG=True` for local HTTP development (`DJANGO_DEBUG=False` enables HTTPS redirect, HSTS, and `Secure` session/CSRF cookies). PostgreSQL can be configured via `DB_ENGINE=postgres`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` in `.env`.

4. **Apply migrations and initialize roles**
   ```bash
   python manage.py migrate
   python manage.py setup_roles
   ```

5. **Create an initial superuser / admin**
   ```bash
   python manage.py createsuperuser
   ```

6. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/`.

---

## Testing & Verification

- **Run full test suite (`oiml/tests/` + `test_suite/`)**:
  ```bash
  pytest -q
  ```
- **Check Django configuration & pending migrations**:
  ```bash
  python manage.py check
  python manage.py makemigrations --check --dry-run
  ```
- **Run production security deployment check**:
  ```bash
  DJANGO_DEBUG=False DJANGO_ALLOWED_HOSTS=reports.example.com python manage.py check --deploy --fail-level WARNING
  ```
