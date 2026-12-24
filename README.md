# CodeCelix Healthcare AI Receptionist

An AI receptionist for clinics in the Gulf (GCC). It talks to patients in **Arabic and English**, on the
**website, WhatsApp and by voice**. It answers common questions, asks about symptoms, books appointments,
sends reminders and hands the chat to a real person when needed.

> **This is a demo, not a medical product.** All clinics, doctors and patients are made up. It is not
> connected to a real clinic system, and it never diagnoses or prescribes. Do not enter real patient data.

## Features

- **Two languages.** Detects Arabic or English in each message, understands Gulf Arabic, and switches the
  page between right-to-left and left-to-right.
- **Booking.** Department, branch, day and time, with a 5-minute hold on the chosen slot. A Redis lock and a
  database constraint stop two patients from getting the same slot.
- **Emergency check.** Plain code looks for emergency words before any AI runs. A match shows the ambulance
  number and alerts staff at once.
- **Limited AI.** The model only fills in a form (intent, confidence, department, branch, question). Every
  sentence a patient sees was written in advance, so the model cannot invent medical advice.
- **Privacy.** Phone numbers, ID numbers and emails are removed before text goes to the model. Only the last
  4 digits of an ID or insurance number are saved.
- **Staff dashboard.** Waiting list, live chat in both directions, patient details and appointments.
  Emergencies come first, with a sound.
- **WhatsApp.** The same chat with buttons and lists, plus cancel and reschedule.
- **Reminders.** 24 hours and 2 hours before the visit, with Confirm, Reschedule and Cancel buttons. A demo
  mode shortens this to 1 and 2 minutes after booking.
- **Voice.** "Call the clinic" in the browser, answered by the same chat logic. See [Limits](#limits).

## Architecture

```mermaid
flowchart LR
    patient([Patient])
    team([Clinic staff])

    subgraph channels [Channels]
        web["Website chat<br/>React"]
        wa["WhatsApp<br/>Meta Cloud API"]
        vapi["Voice call<br/>Vapi"]
    end

    subgraph backend [FastAPI backend]
        emergency{"Emergency<br/>words?"}
        brain["Chat logic<br/>LangGraph"]
        booking["Booking and<br/>reminder rules"]
        staffapi["Staff API<br/>live updates"]
    end

    subgraph stores [Data]
        pg[("PostgreSQL<br/>mock clinic system")]
        redis[("Redis<br/>locks and cache")]
        qdrant[("Qdrant<br/>FAQ search")]
    end

    gemini["Gemini<br/>free tier"]
    n8n["n8n<br/>every 30 seconds"]
    dashboard["Staff dashboard<br/>React"]

    patient --> web & wa & vapi
    web & wa & vapi --> emergency
    emergency -- no --> brain
    emergency -- yes --> staffapi
    brain --> booking
    brain --> qdrant
    brain -- "at most one call per message" --> gemini
    brain -- handoff --> staffapi
    booking --> pg
    booking --> redis
    n8n --> booking
    staffapi <--> dashboard
    team --> dashboard
```

The model, the clinic system and the insurance check are behind small interfaces (`LLMProvider`,
`PMSAdapter`, `InsuranceVerifier`), so real ones can replace them.

## Tech stack

| Part | Technology |
|---|---|
| Website and dashboard | React 19, TypeScript, Tailwind CSS, Vite |
| Backend | Python 3.11, FastAPI, SQLAlchemy, Alembic |
| Chat logic | LangGraph, Gemini (free tier) |
| FAQ search | Qdrant, with a multilingual embedding model that runs locally |
| Data | PostgreSQL 16, Redis 8 |
| Reminders | n8n, self-hosted |
| Channels | WhatsApp Cloud API (test number), Vapi |
| Tests | pytest, Vitest, Playwright |

## Project structure

```
backend/app/api/        REST endpoints and webhooks
backend/app/agents/     the chat graph and all replies
backend/app/services/   booking, emergency check, FAQ search, reminders, staff chats
backend/app/whatsapp/   incoming messages, buttons, send queue
backend/app/voice/      voice calls
backend/migrations/     database migrations
backend/tests/          backend tests
frontend/               website, chat widget and staff dashboard
data/                   made-up clinics, doctors and FAQs
n8n/                    reminder workflow
ngrok/                  rules for the backup tunnel
```

## Setup

Built and tested on Windows 10 with 8 GB of RAM. The one-click scripts are for Windows only. The commands
below should also work on macOS and Linux, but that has not been tested.

**You need**

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.11
- [Node.js](https://nodejs.org/) 22.12 or newer
- Optional: a free [Gemini API key](https://aistudio.google.com/apikey)

**1. Get the code and make your settings file**

```
git clone https://github.com/Mohsin801/codecelix-healthcare-demo.git
cd codecelix-healthcare-demo
cp .env.example .env
```

**2. Fill in `.env`.** The file explains every value. Never commit it.

| Value | Needed for |
|---|---|
| `POSTGRES_PASSWORD`, `N8N_ENCRYPTION_KEY`, `N8N_OWNER_PASSWORD`, `REMINDER_SECRET` | **Required**, or Docker Compose does not start. Make them up yourself |
| `STAFF_ACCOUNTS` | Logging in to the staff dashboard, such as `sara:some-password` |
| `GEMINI_API_KEY` | Understanding free text. Without it, buttons, known questions and the emergency check still work, and other messages are offered to staff |
| `WHATSAPP_...` | WhatsApp |
| `VAPI_...` | Voice calls |

**3. Start the databases and load the made-up data**

```
docker compose up -d --wait postgres redis qdrant
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.seed
uv run python -m app.faq_index
```

The last command downloads the embedding model once (about 240 MB).

**4. Build the website and start the server**

```
cd ../frontend
npm ci
npm run build
cd ../backend
uv run python -m app.serve
```

Open <http://127.0.0.1:8010> for the website and <http://127.0.0.1:8010/staff> for the dashboard.

Free times cover 14 days. Run `app.seed` again later to add new days.

### WhatsApp, reminders and voice (optional)

These need a public address, so install [cloudflared](https://developers.cloudflare.com/cloudflare-one/connect-networks/downloads/)
first. No Cloudflare account is needed.

- **WhatsApp:** make a Meta app named `CodeCelix Clinic Demo` with the WhatsApp product, and subscribe its
  webhook to `messages`. For another name, change `APP_NAME` in `backend/app/whatsapp/address.py`. Then fill in
  the `WHATSAPP_` values.
- **Reminders:** set `DEMO_MODE=true` to get them 1 and 2 minutes after booking.
- **Voice:** fill in the `VAPI_` values. Calls use Vapi credit.

On Windows, `start-demo.cmd` then starts everything, tells Meta and Vapi the new address, and ends with READY
or with what is missing. `stop-demo.cmd` stops it. Only two webhook paths are public. The website, the dashboard
and all other APIs stay on your computer.

## Tests

The tests use a fake model, a fake Meta and a fake Vapi. They cost nothing and send no real messages. The three
databases must be running, and the tests make their own separate databases.

```
cd backend
uv run pytest -q
uv run ruff check .

cd ../frontend
npm test
npm run e2e
```

`npm run e2e` runs the browser tests and needs Google Chrome. `uv run pytest -q -m model` checks the real
embedding model and needs about 525 MB of free RAM.

## Limits

- **Demo only.** It runs on one laptop. It has no production hosting, no encryption at rest and no compliance
  with health data laws.
- **Made-up data only.** The free Gemini tier may use prompts to improve Google products, so real patient data
  must never be entered.
- **Mock clinic system.** Appointments are saved in the project's own database. No real clinic software is
  connected. The insurance check is also a mock, and an ID number is only checked for its format.
- **Voice has not been tested with a real call.** It is built and passes its tests against a fake Vapi. Sound
  quality, Arabic recognition and cost per minute are unknown.
- **WhatsApp** uses Meta's test number, which can write to at most 5 verified phones. Booking, cancelling,
  rescheduling, staff chat and English reminders were checked on a real phone. An Arabic reminder was not.
- **Reminders** go only to WhatsApp bookings, and only within 24 hours of the patient's last message. Later ones
  would need a message template approved by Meta.
- **The emergency word list is not complete.** It cannot cover every wording and must not be relied on in a real
  emergency.
- **Simple security.** Staff passwords are plain text in `.env`, and the patient API has no login or rate limit.
