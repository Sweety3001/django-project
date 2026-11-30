# NAWI Test Report Generator (OIML R 76-1 / R 76-2)

Django 5.2 LTS web application with a pure-Python OIML R 76-1 metrological calculation engine (`oiml/`) for Non-Automatic Weighing Instrument (NAWI) testing, review workflows, and sealed A4 PDF report generation.

## Local Setup

1. **Create and activate a virtual environment**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(On Linux/macOS: `source .venv/bin/activate`)*

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   Copy `.env.example` to `.env` (never commit `.env` to git):
   ```powershell
   Copy-Item .env.example .env
   ```
   Generate a secret key and set `DJANGO_SECRET_KEY` in `.env`:
   ```bash
   python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
   ```
   For local development over HTTP, keep **`DJANGO_DEBUG=True`** in `.env` (setting `DJANGO_DEBUG=False` automatically enables production HTTPS redirect, HSTS, and `Secure` cookie flags).

4. **Apply database migrations**
   ```bash
   python manage.py migrate
   ```

5. **Initialize RBAC groups and permissions (`Admin`, `Tester`, `Reviewer`)**
   ```bash
   python manage.py setup_roles
   ```

6. **Create an administrator account**
   ```bash
   python manage.py createsuperuser
   ```

7. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/`.

## Running Tests & Security Checks

- Run the full test suite (`oiml/tests/` and `test_suite/`):
  ```bash
  pytest -q
  ```
- Run Django's production deployment check:
  ```bash
  DJANGO_DEBUG=False DJANGO_ALLOWED_HOSTS=reports.example.com python manage.py check --deploy --fail-level WARNING
  ```
