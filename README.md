
# Face Attendance Tracker

A smart **employee attendance management system** that uses **facial recognition** to automatically record employee check-ins and check-outs.

Instead of manually entering attendance, employees simply stand in front of a camera. The system identifies them and records their attendance automatically.

---

## Features

* **Face-based attendance**

 * Detect and recognize employees using a camera.
* **SFace recognition**

 * Deep 128-dimensional face embeddings matched by cosine distance, instead of the older LBPH histogram model. Robust to lighting and much better at telling similar-looking people apart.
* **Press-to-record Check-In / Check-Out**

 * The kiosk never records on its own. The person looks at the camera and presses a large **Check In** or **Check Out** button; only then is the scan sent and recorded. A mismatch (checking out before checking in, or checking in twice) is refused with a plain message.
* **Working Hours Calculation**

 * Automatically calculates the employee's total working duration.
* **Fixed 09:30 Shift Start**

 * Office check-ins after `LATE_AT` (default **09:30**) are marked **Late**, on the server.
* **Field / Ground Crew Mode**

 * Delivery and ground-crew staff are not on a shift: each scan logs a single **visit**, with no check-out, no hours and no late marking — as many visits per day as they make. Reported separately from office attendance.
* **Check-In Buffer**

 * After any check-in, the next one is refused for `CHECKIN_BUFFER_SECONDS` (default 8) so two people cannot be recorded at once. Server-enforced, with `Retry-After`.
* **Employee Registration**

 * Add new employees and register their facial data.
* **Attendance Records**

 * View daily attendance, field visits, and employee history.
* **Admin Dashboard**

 * Manage employees and monitor attendance.
* **Face Verification**

 * Matches a detected face against registered employees before creating an attendance record.
* **Duplicate Scan Protection**

 * Prevents accidental repeated check-ins/check-outs.
* **Optional Check-Out Minimum**

 * No minimum by default, so staff on site visits can check out whenever they leave. Set `MIN_CHECKOUT_HOURS` above 0 to require a minimum time after check-in; it is enforced on the server.
* **Secure Kiosk + Admin Console**

 * Employees use the public kiosk with their face and **no accounts or passwords**. All employee data, logs, and face enrollment live behind a password-protected administrator console.
* **Encrypted at Rest**

 * Employee details, attendance timestamps, and face templates are encrypted at rest with authenticated encryption using `ATTENDANCE_MASTER_KEY`.

---

## How It Works

```text
 Camera
 │
 ▼
 ┌──────────────┐
 │ OpenCV │
 │ Face Detect │
 └──────┬───────┘
 │
 ▼
 Face Recognition
 │
 ▼
 Employee Found?
 / \
 No Yes
 │ │
 ▼ ▼
 Unknown Face Check Attendance
 │
 ┌──────────┴──────────┐
 │ │
 No attendance Checked in
 today already
 │ │
 ▼ ▼
 CHECK-IN CHECK-OUT
 │ │
 └──────────┬──────────┘
 ▼
 Database
 │
 ▼
 Dashboard
```

### Attendance Logic

The system determines the action automatically:

```text
First scan of the day
 ↓
 CHECK-IN
 ↓
Employee works
 ↓
Second scan
 ↓
Has the check-out
buffer (default 4h)
passed since check-in?
 / \
 No Yes
 │ │
 │ CHECK-OUT
 │ │
Rejected with Calculate
"unlocks at" time working hours
```

Employees do not need to manually select **Check In** or **Check Out**.

#### Office vs. field / ground crew

Every employee has a **Staff Type**, which changes how a scan is recorded:

| | Office | Field / Ground Crew |
|---|---|---|
| Shift start | Fixed, `LATE_AT` (default **09:30**) | None — arrive any time |
| Scan records | Check-in, then check-out | One **visit**, per scan |
| Late marking | Yes, after 09:30 | Never |
| Working hours | Calculated at check-out | Not applicable |
| Multiple per day | No (one in/out pair) | Yes — three deliveries = three visits |

Visits are kept in their own `field_visits` table and their own report section,
Excel sheet and dashboard tile, so the office KPIs (present, late, average
hours) always mean desk staff. Set the type when registering an employee, or
change it later with `PATCH /api/employees/{id}`.

#### Check-in buffer

After any check-in or visit, further check-ins are refused for
`CHECKIN_BUFFER_SECONDS` (default 8) with HTTP `429` and a `Retry-After`
header. This stops the camera from reading the person still standing at the
kiosk as a second check-in — which is also the moment mis-reads are most
likely. Check-**out** is never buffered, so leaving is never delayed. Set the
value to `0` to disable. It is in-process state, and the app runs a single
worker, so no coordination is needed.

---

## Tech Stack

### Backend / Recognition

* **Python**
* **FastAPI** backend with signed, HttpOnly admin session cookies
* **OpenCV** Haar cascade (detection) + **SFace** (recognition)
* **cryptography** (Fernet) authenticated encryption for data at rest

#### About the recognition model

Recognition uses **SFace** (the 2021dec OpenCV model-zoo release): a deep model
that maps a 112×112 face crop to a 128-dimensional embedding, matched by
cosine distance. This replaced the older **LBPH** histogram model, which is
noticeably weaker — SFace is far better at telling similar-looking people apart,
which is the failure that actually matters at a check-in desk.

Details worth knowing:

* The stored "template" is a **512-byte embedding, not a picture** — 50× smaller
 than an LBPH crop, and it is encrypted before it is written anywhere.
* A match is the **lowest** distance across all of that person's stored
 embeddings, so enrolling several photos of the same person measurably helps.
* Crops get **CLAHE** lighting normalisation first, so dim or unevenly lit faces
 still match. (Verified: a face darkened to 45% brightness still matched at
 distance 0.195 against a 0.363 threshold.)
* The model file (37 MB) is **downloaded and checksum-verified during the Docker
 build**, not committed to git. If the download is wrong the build fails rather
 than shipping a kiosk that cannot recognise anyone.
* `FACE_THRESHOLD` is the accept/reject distance (default `0.363`, the
 calibrated LFW-masked value). Lower it if wrong people are being accepted;
 raise it if real staff are being refused.
* Cosine distance is computed in NumPy rather than with `FaceRecognizerSF.match`,
 which returns wrong values in current OpenCV 5 builds (it reports `1.0` for
 identical embeddings).
* **Anyone enrolled under the old LBPH model must re-enrol once.** LBPH crops
 are detected by size and skipped, with a warning in the log; such an employee
 is reported as *not enrolled* so the admin UI offers a re-enroll instead of
 leaving them permanently unrecognisable.

Improvements that never touch stored templates:

* **Additive enrollment** — the *Add samples* path appends new embeddings to a
 person's existing ones without ever deleting them; near-duplicate poses are
 skipped and the per-person cap (default 5) is enforced by refusing further
 additions, not by evicting. Because a match is the lowest distance across all
 of a person's templates, every added sample makes recognition more forgiving.
* **Quality gates** — scans that are blurry, too dark, too bright, or with the
 face too small are answered with an actionable `LOW_QUALITY` message ("hold
 still", "move closer") instead of a silent reject. The **same gates run at
 enrollment**, so a blurry or badly lit photo is skipped and reported ("2 of 5
 photos were too blurry") instead of becoming a permanently useless template.
* **Burst enrollment** — the admin camera captures **3 frames per submit**, so
 a first enrollment gets lighting and pose coverage right away.
* **Multi-frame scans** — the kiosk sends a short 3-frame burst per attempt;
 the backend only accepts a label that wins a majority, so one smeared frame
 no longer fails a real person and one lucky frame can no longer clock a
 stranger in.
* **Ambiguity gate** — when the two best matches are closer together than
 `FACE_MARGIN` (default `0.04`), the scan is rejected rather than guessed.
* **Near-miss coaching** — a scan that almost matches (within `FACE_NEAR_MISS`
 of the threshold) tells the employee to ask an admin for more photos — the
 exact fix for the failure, surfaced at the moment it happens.
* **Liveness heuristic** — a burst whose frames are pixel-identical (a held-up
 photo or frozen screen) is rejected with "move slightly and try again". It is
 a cheap first step, not a security boundary, and is disabled with
 `FACE_MIN_MOTION=0`.
* **YuNet detector** — set `FACE_DETECTOR=yunet` to replace the Haar cascade
 with the tiny YuNet DNN, which is markedly better at side angles and partial
 faces. Storage is untouched; validate it on live scans before making it the
 default for a site. The model ships in the Docker image next to SFace.
* **Sample counts** — the employee list shows how many stored samples each
 person has, so an admin can tell at a glance who needs another enrollment.
* **Detection recovery** — a frame where no face is found is retried, cheapest
 first: on an enlarged copy (small / distant faces), then on a contrast- and
 brightness-lifted copy (dim or backlit rooms). The lift is used for *finding*
 the face only; the embedding is still cut from the untouched pixels, so every
 stored template stays valid. Disable with `FACE_ENHANCE_RETRY=0`.
* **Nearest-face selection** — with several faces in view, boxes scoring within
 `FACE_PICK_RATIO` (default `0.75`) of the best compete on size, so the person
 at the kiosk beats a confident-but-distant bystander. Faces cut off by the
 frame edge are clipped (they used to crash the crop) or rejected when over a
 third is missing.
* **Burst fusion** — when a 3-frame burst has no majority, the frame embeddings
 are averaged and judged by the *same* threshold and margin as a single scan.
 It never overrides a frame that matched someone else. Disable with
 `FACE_FUSE_FRAMES=0`.

### Phone-number fallback

For anyone whose face will not scan, the Live Scan page has a large
**"Can't scan? Press here to use your phone number"** button under the camera.
It opens the dedicated **Phone Check-In** tab (`#/phone`, also in the sidebar).
The tab is built for non-technical users: a big on-screen keypad, a large
number display, and one big green **Check In / Check Out** button. The person
types the number on their profile, then presses **Check In** or **Check Out**;
the kiosk takes a snapshot from the live camera and attendance is recorded
(source `phone`), a large welcome dialog appears, and the kiosk returns to the
face scan on its own (also after 90 s of inactivity).

A number is weaker proof than a face, so the fallback leaves a trail and is
rate-limited on its own:

* the snapshot is stored **encrypted** and shown to admins as a `photo` link on
 the Attendance page (flagged `no face` when none was visible in it);
* snapshots are deleted after `PHONE_SNAPSHOT_DAYS` (default `30`, `0` = keep);
* nothing is recorded if the snapshot is missing or unreadable (set
 `PHONE_FALLBACK_REQUIRE_SNAPSHOT=0` to allow check-in with a dead camera);
* unknown, inactive and invalid numbers all get the same wording, and a number
 shared by two people is refused rather than guessed;
* `PHONE_RATE_LIMIT` / `PHONE_RATE_WINDOW` (default 6 per 60 s per client);
* `PHONE_FALLBACK_ENABLED=0` switches it off and hides the button.

Numbers match on their last ten digits, so `+91 98300 12345` and `9830012345`
are the same number. Enter phone numbers on each employee's profile for the
fallback to work.

### Database

* **PostgreSQL** — set `DATABASE_URL`. Required for ephemeral hosts (Render free, Heroku, most PaaS) because the container filesystem is wiped on every deploy, which deletes local data.
* **SQLite** (default) — single-file, zero-config. Fine for a kiosk that runs on a machine you control, where the data directory persists on its own.

### Frontend

* **React**
* HTML / CSS / JavaScript

### Hardware

* Webcam / USB camera
* Computer or attendance kiosk

---

## Project Structure

```text
face-attendance-tracker/
│
├── backend/
│ ├── main.py # FastAPI app: admin console, public scan kiosk
│ ├── face_recognition.py# detector (Haar/YuNet) + SFace embeddings, quality gates, voting
│ ├── face_store.py # encrypted template storage (files or Postgres)
│ ├── attendance.py # check-in/out, visits, buffers, working hours
│ ├── store.py # employee/attendance data access
│ ├── database.py # SQLite / PostgreSQL connection layer
│ ├── security.py # encryption, sessions, password check
│ ├── limits.py # in-process rate limiting
│ ├── scheduler.py # once-daily Excel/backup sync
│ ├── excel_sync.py # Excel workbook upload (OneDrive for Business)
│ ├── backup_sync.py # encrypted database backups
│ ├── onedrive.py # Microsoft Graph client
│ ├── seed_data.py # boot-time roster + template restore
│ └── models/ # SFace + YuNet onnx (fetched at build, gitignored)
│
├── frontend/
│ ├── src/
│ ├── public/
│ └── package.json
│
├── data/
│ └── .gitkeep
│
├── .github/workflows/ci.yml # tests + frontend build on every push
├── requirements.txt
├── Dockerfile
├── render.yaml
├── .gitignore
└── README.md
```

> The project structure may change as development progresses.

---

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/face-attendance-tracker.git
cd face-attendance-tracker
```

### 2. Create a Python virtual environment

```bash
python -m venv venv
```

Activate it:

**Linux/macOS**

```bash
source venv/bin/activate
```

**Windows**

```bash
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Run the application

```bash
python main.py
```

---

## Employee Registration

Before an employee can use the attendance system, their facial data needs to be registered.

Example flow:

```text
Employee Registration
 │
 ▼
Enter Employee Details
 │
 ▼
Capture Face
 │
 ▼
Generate Face Embedding
 │
 ▼
Store Employee Record
 │
 ▼
Employee Ready 
```

Example employee record:

```text
Employee ID : EMP001
Name : John Doe
Department : Development
Face Data : Registered
```

---

## Attendance Record

Each attendance entry can contain information such as:

| Field | Description |
| ------------ | -------------------------- |
| Employee ID | Unique employee identifier |
| Date | Attendance date |
| Check-In | Time employee arrived |
| Check-Out | Time employee left |
| Hours Worked | Total working duration |
| Status | Present / Late / etc. |

Example:

```text
Employee: EMP001
Date: 2026-09-17
Check-In: 09:31 AM
Check-Out: 06:12 PM
Worked: 8h 41m
Status: Present
```

---

## Privacy & Security

Facial recognition involves **biometric information**, so the system should be designed with privacy and security in mind.

Recommended practices:

* Do not publicly expose employee facial data.
* Store facial embeddings securely.
* Restrict access to attendance records.
* Use encryption where appropriate.
* Obtain required employee consent/notice.
* Provide a fallback attendance method when facial recognition fails.
* Follow applicable privacy and employment laws for the deployment location.
* Avoid storing raw face images unless they are genuinely required.

---

## Access Model & Deployment

The tracker has exactly two experiences, so nothing depends on employees remembering passwords or keys.

| Who | How they sign in | What they can do |
| ------------------ | ------------------------------ | -------------------------------------------------- |
| **Employees** | Face scan at the public kiosk | Check in / check out only — no data is exposed |
| **Administrators** | Password on the admin console | Enroll faces, manage employees, view all logs |

* The kiosk scan route is the only public API. It only creates attendance for an **enrolled, active, recognized** face.
* **Enrollment is never public** — only an administrator can register an employee and capture their face, so strangers can't add themselves to the system.
* Employee logs, statistics, departments, employee records, and manual overrides all return `401` without a valid administrator session.
* An admin session lasts `ADMIN_SESSION_TTL` (default 8h) and is tracked with a signed, HttpOnly cookie. Use the **Admin · Logout** button when done.

### First-time deployment

1. Install dependencies and copy the example config:

 ```bash
 pip install -r requirements.txt
 cp .env.example .env
 ```

2. Edit `.env`:

 * `ADMIN_PASSWORD` — choose a strong random value. This is the **only** password in the system; keep it with the company owner(s), not printed in the office.
 * `ATTENDANCE_MASTER_KEY` — generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. It encrypts all employee data and face templates at rest. Back it up; losing it makes encrypted data unrecoverable.
 * `MIN_CHECKOUT_HOURS` — optional minimum time between check-in and check-out. Default `0` (no minimum), so site visits are not blocked.
 * `ALLOWED_ORIGINS` — the exact browser origin (your kiosk/server hostname). Never `*`.
 * `ENVIRONMENT=production` to enable secure cookies.

3. Build the frontend once, then start:

 ```bash
 cd frontend && npm install && npm run build && cd ..
 python main.py
 ```

4. Open the app, go to **Employees → Register Employee**, add each person, and **Enroll** their face from the admin console. Verify one real check-in followed by an early rejected check-out before opening the kiosk to staff.

> The app reads `.env` automatically at startup. After changing `.env`, restart the service.

### Using PostgreSQL

Hosting providers with an ephemeral filesystem (Render's free tier, Heroku, and
most other PaaS) delete the container on every deploy, so the default SQLite file
is lost each time. Point `DATABASE_URL` at a managed PostgreSQL database and the
attendance history survives redeploys.

1. Create a free database (for example Neon or Supabase) and copy its
 **pooled** connection string — the one ending in `-pooler`. The app holds a
 small connection pool open, so the pooled endpoint avoids exhausting the
 provider's connection limit.
2. Set it in the host's environment as `DATABASE_URL`, and set `PG_POOL_MAX` to a
 small number such as `5` on free tiers.
3. Restart. `GET /api/health` reports `"database": "postgres"` once it is
 connected. Tables are created automatically on first start.

Leave `DATABASE_URL` unset to keep using SQLite. If `DATABASE_URL` is set but
unreachable, the app fails to start rather than silently falling back to an empty
local database. Keep `ATTENDANCE_MASTER_KEY` unchanged for the life of the
database: every stored field is encrypted with it, and changing it makes existing
rows unreadable.

On PostgreSQL the enrolled **face templates are stored in the database too**, as
encrypted rows, not as files in the container. Enrolling someone from the admin
console therefore survives a redeploy on its own — no export or copy step. On
SQLite they stay under `data/faces` as before, which is fine because a local
kiosk's disk persists.

---

## Microsoft 365 / Excel Sync + Encrypted Backup *(optional)*

Push attendance records to a real **Excel** workbook in **OneDrive for Business** every day, and take **encrypted backups** of the whole database (including face templates) so data survives cloud restarts.

* Requires a **Microsoft 365 work/school account** (e.g. Business Basic) — the consumer `@outlook.com` plan does **not** expose the Excel/OneDrive APIs.
* Uses **app-only (client credentials)** auth via an Entra ID app, so no refresh token is stored on the server (important on ephemeral cloud disk).
* **Face templates never leave the server unencrypted** — they stay Fernet-encrypted under `ATTENDANCE_MASTER_KEY`. Excel only ever receives the *attendance records* and an *employee roster* (with a "Face Enrolled" yes/no column). The daily backup archive is the only place full face data goes, and it is encrypted a second time before upload.

### Where to get the API keys (one-time, ~10 min)

1. Sign in to [portal.azure.com](https://portal.azure.com) with your **Microsoft 365 admin/owner** account.
2. **Microsoft Entra ID → App registrations → New registration**:
 * Name: `Attendance Tracker`
 * *Supported account types*: **Accounts in this organizational directory only**
 * Register.
3. On the app's **Overview** page copy:
 * **Application (client) ID** → `MS_CLIENT_ID`
 * **Directory (tenant) ID** → `MS_TENANT_ID`
4. **Certificates & secrets → Client secrets → New client secret** → copy the **Value** immediately → `MS_CLIENT_SECRET`.
5. **API permissions → Add a permission → Microsoft Graph → Application permissions** → add **`Files.ReadWrite.All`** → **Grant admin consent** (you are the admin, so it applies instantly).
6. `MS_DRIVE_UPN` = the **email/UPN** of the OneDrive for Business account that should receive the exports (e.g. `you@yourcompany.com`). That user just needs a normal Business Basic license.

### Environment variables

| Variable | Purpose | Example |
| -------------------- | --------------------------------------------------- | ------- |
| `MS_CLIENT_ID` | Entra app (client) ID (step 3) | `62cd…` |
| `MS_CLIENT_SECRET` | Entra app client secret (step 4) | `abc…` |
| `MS_TENANT_ID` | Entra directory (tenant) ID (step 3) | `e1d…` |
| `MS_DRIVE_UPN` | OneDrive owner's email (step 6) | `owner@company.com` |
| `MS_FOLDER` | OneDrive folder for workbook + backups | `Attendance Tracker` |
| `MS_EXCEL_FILENAME` | Excel workbook name | `Attendance.xlsx` |
| `MS_SYNC_TIME` | Daily sync time in **UTC** (`HH:MM`) | `23:30` |
| `MS_BACKUP_KEEP` | Encrypted backups to keep (older ones pruned) | `14` |
| `MS_EXCEL_ENABLED` | Set `0` to disable the Excel push only | `1` |
| `MS_BACKUP_ENABLED` | Set `0` to disable the encrypted backup only | `1` |

### How it works

* A background task runs once per day at `MS_SYNC_TIME` (UTC) and once shortly after every boot.
* **Excel sync** regenerates a full `.xlsx` (sheets: `Summary`, `Attendance`, `Employees`) and overwrites `MS_FOLDER/MS_EXCEL_FILENAME` in the owner's OneDrive. It is one-way — edits you make in Excel are overwritten on the next push.
* **Encrypted backup** snapshots the SQLite DB (consistently, via the sqlite backup API), bundles it with the face-template files, encrypts the whole archive with `ATTENDANCE_MASTER_KEY` via Fernet, and uploads to `MS_FOLDER/backups/`. Old backups are pruned to `MS_BACKUP_KEEP`.
* The admin dashboard shows connection status and **Sync to Excel** / **Encrypted Backup** buttons (`POST /api/excel/sync`, `POST /api/backup/now`).

---

## Anti-Spoofing

A first heuristic already ships: a multi-frame burst whose frames are
pixel-identical — a held-up photo or a frozen screen — is rejected with an
actionable message (`FACE_MIN_MOTION`, enabled by default). It is deliberately
conservative and is **not** a security boundary.

A future version will include proper **liveness detection** to further reduce
attempts to authenticate using:

* Photos
* Printed images
* Screens displaying an employee's face
* Other simple presentation attacks

Planned flow:

```text
Face Detected
 ↓
Liveness Check
 ↓
Real Person?
 / \
 No Yes
 │ │
Reject Recognize
 │
 ▼
 Record Attendance
```

---

## Roadmap

### Phase 1 — Core System

* [x] Project setup
* [x] Webcam integration
* [x] Face detection
* [x] Employee registration
* [x] Face recognition (SFace embeddings)
* [x] Automatic check-in
* [x] Automatic check-out

### Phase 2 — Attendance Management

* [x] SQLite database
* [x] PostgreSQL backend for ephemeral deploys
* [x] Attendance history
* [x] Working-hours calculation
* [x] Duplicate scan prevention
* [x] Fixed 09:30 shift start / late marking
* [x] Check-in buffer (one person at a time)
* [x] Field / ground crew visit tracking
* [x] Employee management

### Phase 3 — Dashboard

* [x] React dashboard
* [x] Daily attendance view
* [x] Employee search
* [x] Attendance filters
* [x] Reports/export

### Phase 4 — Security

* [x] Secure biometric storage
* [x] Admin authentication (rate-limited login)
* [x] Role-based access (kiosk vs admin console)
* [ ] Full liveness detection (a pixel-identical burst is already rejected by a heuristic; challenge/response liveness is future work)

### Phase 5 — Deployment

* [x] Kiosk mode (public face-scan kiosk, rate limited)
* [x] PostgreSQL support (optional backend for ephemeral hosts)
* [ ] Multi-device support (several kiosks sharing one database)
* [x] Cloud deployment (Docker image + Render blueprint, auto-deployed)
* [x] Backup and recovery (encrypted backups to OneDrive for Business)

---

## Current Status

 **Under Development**

This project is currently being developed and features may change as the system evolves.

---

## Contributing

Contributions, ideas, and improvements are welcome.

1. Fork the repository
2. Create a feature branch

```bash
git checkout -b feature/your-feature
```

3. Commit your changes

```bash
git commit -m "Add your feature"
```

4. Push the branch

```bash
git push origin feature/your-feature
```

5. Open a Pull Request

---

## License and ownership

No project-wide license is currently provided. Do not assume permission to copy, modify, or redistribute this repository. The attendance system processes employee and biometric data; deployment and reuse require authorization from the relevant organization and compliance with its privacy and retention requirements. Third-party dependencies remain under their own licenses.

---

## Author

**Lunatic Layman**

Built with using Python, OpenCV, and modern web technologies.

---

 If you find this project useful, consider giving the repository a star!

## Deployment and data-preservation notes

The repository includes a Docker deployment definition and a Render blueprint. Production configuration expects PostgreSQL through `DATABASE_URL`; it also requires an administrator password, an encryption master key and the appropriate allowed-origin configuration. Optional Microsoft 365/OneDrive sync variables are documented in `render.yaml`.

**Protect existing attendance data:** deploy code and schema changes without deleting or recreating the production database or its face-enrollment records. Back up PostgreSQL before migrations or maintenance. Keep the existing `ATTENDANCE_MASTER_KEY` stable: encrypted employee records and face templates may become unreadable if the key changes. Never commit database exports, employee images, face templates, passwords or keys.

The repository's Render blueprint configures YuNet detection and SFace recognition. Enrollment is intended to be additive: adding samples should not evict existing samples. Confirm the live environment's `FACE_MAX_TEMPLATES`, detector and threshold settings before changing them; local defaults and deployment values may differ.

For deployment checks, verify `/api/health`, camera permissions/origin, administrator login, employee enrollment, check-in/check-out and field-visit flows. A successful health response alone does not prove browser camera capture or recognition works on every kiosk.

### BT Projects employee portal

The portal is served at `/portal/` and uses the existing attendance database. Employees sign into the single BT Projects Microsoft Entra tenant. The portal requires a Microsoft Graph member profile with a primary email ending in exactly `@btprojects.co.in`, then matches an HR invitation to that address and binds it to the Microsoft account's stable directory ID.

In the BT Projects Entra tenant, register a single-tenant **Web** app with redirect URI `https://attendance-tracker-v4sa.onrender.com/portal/auth/callback`. Grant delegated Microsoft Graph **User.Read**. Set the app ID and client secret as `PORTAL_ENTRA_CLIENT_ID` and `PORTAL_ENTRA_CLIENT_SECRET` in the Render service environment, then deploy. The initial HR account is `intern@btprojects.co.in`. The portal fails closed until Microsoft configuration is present. Sign-in holds an encrypted, one-use authorization flow server-side and issues a time-limited, secure session cookie. The underlying kiosk remains at its current address.

#### What staff and HR see

| Page | Staff | HR account |
|---|---|---|
| Home, attendance, tasks, to-dos, salary slips, my details | Their own only | Only if HR also links an employee record |
| Notices, documents | Read | Read, add and remove |
| People | Name, department, job and linked work email of active staff | Same |
| HR workspace | No access | Invites, access, tasks, salary slips, notices, documents, activity |

- Clock times are stored in UTC and shown in Indian time.
- Phone numbers never appear in People, because the kiosk accepts a phone number as a check-in fallback. My details shows only the last four digits to their owner.
- Documents are https links. The files, and the rules on who can open them, stay in SharePoint or OneDrive.
- Notices and document links are encrypted at rest and included in the PostgreSQL backup. Backups made before these pages existed still restore.

#### Portal rollout and recovery

- Enable Microsoft Entra MFA for the portal application through a Conditional Access policy where available. Verify the policy applies to the HR account before it publishes live payroll. Deploy and verify with the HR account and a separate employee account. Try an outside address and verify HR can suspend the employee's access.
- The PostgreSQL export in the existing encrypted attendance backup includes portal account links, assigned tasks, to-dos, salary slips, and HR audit records. It omits pending invite credentials, login flows, and sessions. The backup destination and schedule use the existing OneDrive configuration.
- To rehearse portal recovery, use an isolated empty PostgreSQL database and the original attendance master key from its secure store. Set `DATABASE_URL` to that isolated database and run `python -m backend.portal_recovery /path/to/attendance-backup.bin.enc`. The command restores portal records only and refuses a populated portal database. For a full service recovery, restore the tracker tables as well. Start fresh sessions and reissue pending invites after recovery.
- HR activity shows recent invitation, payroll publication, and access changes with the actor, employee ID, and timestamp. The same transaction records the action and applies the change. The log omits salary amounts, notes, and invitation codes.
