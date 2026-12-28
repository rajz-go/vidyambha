# Vidyambha integrated MVP — secured development build

## Requirements
- Python 3.10+
- Flask 3.x

## Run locally
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Set a persistent secret before starting the app:
```bash
# macOS/Linux
export VIDYAMBHA_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
# Windows PowerShell
$env:VIDYAMBHA_SECRET_KEY = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
```

Create the first administrator (password entry is hidden):
```bash
flask --app app create-admin
```

Start the server:
```bash
python app.py
```
Open http://127.0.0.1:5000

## Parent account workflow
1. Open the site and click **Parent Progress View** to enter the portal.
2. Click **Sign in** and use the administrator account.
3. The **Create parent account** button appears for admins. Select the student, enter a username and a unique password of at least 12 characters, then create the account.
4. Alternatively, the protected `POST /api/admin/parents` endpoint accepts this JSON body:
```json
{
  "username": "parent_username",
  "password": "use-a-unique-password-of-12-chars-or-more",
  "student_slug": "aarav"
}
```
The student slug must already exist. Each student can be linked to only one parent account. Parent accounts are admin-created; there is no public parent registration.

## Security changes
- Passwords are stored as Werkzeug password hashes.
- Login uses Flask sessions with HttpOnly and SameSite=Lax cookies.
- Authenticated state-changing API calls require a session CSRF token.
- Admin, teacher, and parent endpoints are role-gated.
- Parent endpoints enforce the account's linked-student scope.
- Public bootstrap no longer returns parent progress, applicant records, or training records.
- Pod booking requires a parent account and uses the linked student's database name, not a browser-supplied name.
- Flask debug mode is disabled.

## Important limitations
This is a hardened development MVP, not a production-certified education platform. Before public launch, configure HTTPS and `VIDYAMBHA_COOKIE_SECURE=1`, set a persistent secret, back up the database, add rate limiting and account recovery, and complete an independent security/privacy review. Existing seeded students and sample records are demo data, not real student records. Parent messages are stored for admin/mentor follow-up; they are not sent by WhatsApp or email.
