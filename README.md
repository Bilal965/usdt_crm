# CRYPPY Sales & Payment Management CRM (Django)

A modular, secure, responsive Django CRM for tracking daily CRYPPY sales and reconciling payments received through **Airtel**, **Finopay**, **NSDL**, and **Spice Money**.

## Architecture

- `apps.accounts`: Custom `User` model with Role-Based Access Control (`ADMIN`, `MANAGER`, `OPERATOR`, `VIEWER`), login/logout, profile management, and `backup_db` management command.
- `apps.audit`: Immutable audit log tracking logins, record changes, Excel imports, matching decisions, and report exports.
- `apps.clients`: Client directory, real-time DB metrics (total CRYPPY purchased, sales value, payments received, matched count, outstanding balance), and date-filtered statements.
- `apps.sales`: CRYPPY sales CRUD, search/pagination/sorting, DRF API (`/sales/api/`), and original imported row preservation.
- `apps.payments`: Fintech payment management (Airtel, Finopay, NSDL, Spice Money), search/filtering, DRF API (`/payments/api/`), and original imported row preservation.
- `apps.reconciliation`: Operations dashboard + multi-criteria matching engine (Reference, Client, Amount, Date, Fintech) with manual verification queue, manual match/unmatch, and `MatchDecisionHistory`.
- `apps.imports`: Two-file Excel upload (`Pandas` + `OpenPyXL`), actual header inspection, 15-row preview, interactive column mapping, duplicate detection (`SHA-256` file & row hashes), validation flagging, error reporting, and unmodified file retention.
- `apps.reports`: Downloadable **PDF (`ReportLab`)** and **Excel (`OpenPyXL`)** reports, including clean client-facing statements excluding internal notes and other clients' data.

## Local Development Setup

1. **Install Python 3.11+** and create a virtual environment:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   ```bash
   copy .env.example .env
   ```
   Edit `.env` and set a strong `DJANGO_SECRET_KEY`.

4. **Create and run database migrations:**
   ```bash
   python manage.py makemigrations accounts audit clients imports sales payments reconciliation reports
   python manage.py migrate
   ```

5. **Create an admin user:**
   ```bash
   python manage.py createsuperuser
   ```

6. **(Optional) Generate sample test Excel files:**
   ```bash
   python sample_data/generate_sample_excels.py
   ```

7. **Run the development server:**
   ```bash
   python manage.py runserver
   ```
   Visit `http://127.0.0.1:8000/`.

## Running Automated Tests

Run Django's test runner or `pytest`:
```bash
python manage.py test
# or
pytest
```

## Database Backup

Create a timestamped SQLite + JSON fixture backup:
```bash
python manage.py backup_db
```

## Production Deployment Checklist

- Set `DJANGO_DEBUG=False` and a strong random `DJANGO_SECRET_KEY` in environment variables.
- Configure `DJANGO_ALLOWED_HOSTS` to your domain(s).
- Switch `DB_ENGINE=postgres` and provide `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`.
- Serve behind HTTPS (Nginx / Caddy / load balancer) with `SECURE_SSL_REDIRECT=True`.
- Run `python manage.py collectstatic` (served cleanly via WhiteNoise).
