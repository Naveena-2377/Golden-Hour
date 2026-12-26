<div align="center">

```text
 ██████╗  ██████╗ ██╗     ██████╗ ███████╗███╗   ██╗
██╔════╝ ██╔═══██╗██║     ██╔══██╗██╔════╝████╗  ██║
██║  ███╗██║   ██║██║     ██║  ██║█████╗  ██╔██╗ ██║
██║   ██║██║   ██║██║     ██║  ██║██╔══╝  ██║╚██╗██║
╚██████╔╝╚██████╔╝███████╗██████╔╝███████╗██║ ╚████║
 ╚═════╝  ╚═════╝ ╚══════╝╚═════╝ ╚══════╝╚═╝  ╚═══╝

         ██╗  ██╗ ██████╗ ██╗   ██╗██████╗
         ██║  ██║██╔═══██╗██║   ██║██╔══██╗
         ███████║██║   ██║██║   ██║██████╔╝
         ██╔══██║██║   ██║██║   ██║██╔══██╗
         ██║  ██║╚██████╔╝╚██████╔╝██║  ██║
         ╚═╝  ╚═╝ ╚═════╝  ╚═════╝ ╚═╝  ╚═╝
```
### *One-tap road-crash assistance and intelligent hospital guidance*

![Team](https://img.shields.io/badge/Team-Atomic%20Coders-black?style=for-the-badge)
![Hackathon](https://img.shields.io/badge/Hackathon-Road%20Safety%20Innovation%20Challenge%20%26%20Hackathon%202027-red?style=for-the-badge)
![Theme](https://img.shields.io/badge/Theme-Emergency%20Care%20That%20Saves%20Crash%20Victims-darkgreen?style=for-the-badge)
![Build](https://img.shields.io/badge/Build-Proof%20of%20Concept-blue?style=for-the-badge)
![Platform](https://img.shields.io/badge/Platform-PWA%20%2B%20FastAPI%20%2B%20SQLite-6f42c1?style=for-the-badge)
![Coverage](https://img.shields.io/badge/Coverage-Tamil%20Nadu-orange?style=for-the-badge)

**Every second matters.**

Golden Hour is a safety-first emergency-support prototype that helps a bystander report a crash, capture observations, explore suitable hospital options, navigate toward care and hand over structured information — while also giving planners a road-access view through a Gap Map dashboard.

[Project Identity](#01-project-identity) •
[Overview](#02-overview) •
[Key Features](#05-key-features) •
[Architecture](#08-system-architecture) •
[Quick Start](#13-quick-start) •
[Team](#22-team)

</div>

> [!IMPORTANT]
> **Safety notice:** Golden Hour is a working engineering proof of concept, **not a clinically approved emergency-response system**. The current build uses **simulated 108/112 call flows** and must **not** be presented as a live ambulance-dispatch or hospital-command platform.

> [!TIP]
> **What makes Golden Hour strong:** offline-first design, deterministic decision logic, traceable hospital evidence, structured incident handover, multilingual intake, statewide hospital knowledge-base engineering and a planning dashboard for access-gap analysis.

---

## 01. Project identity

| Item | Details |
|---|---|
| **Project name** | Golden Hour |
| **Tagline** | One-tap road-crash assistance and intelligent hospital guidance |
| **Team** | Atomic Coders |
| **Hackathon** | Road Safety Innovation Challenge & Hackathon 2027 |
| **Theme** | Emergency Care That Saves Crash Victims |
| **Repository** | [Naveena-2377/Golden-Hour](https://github.com/Naveena-2377/Golden-Hour) |
| **Current project focus** | Golden Hour 2.0 |
| **Geographic context** | Tamil Nadu, India |
| **Project category** | Emergency-support proof of concept |

### Project snapshot

| Area | Current build | Scalability |
|---|---|---|
| **Hospital intelligence** | Source-derived statewide hospital knowledge base with evidence-aware structure | Gather richer hospital details, more verified trauma capabilities, more emergency contact metadata and stronger facility validation |
| **Emergency integration** | Simulated 108/112 access from the interface | Authorised integration with 108/112 workflows, structured pre-arrival alerts and emergency coordination hooks |
| **First aid support** | Safety-bounded first-aid reference-card support | Real-time guided first-aid video support for bystanders while waiting for professional help, after review and approval |
| **Routing** | OSRM-based route estimation and navigation support | More accurate travel intelligence, live-traffic support and deeper transport-aware route analysis |
| **Coverage analysis** | Gap Map for corridor / road-access planning | Expansion to additional corridors, districts, states and stronger policy-facing analytics |
| **User experience** | Mobile-first PWA with voice/manual fallback | Broader accessibility layers, richer language review and stronger assisted workflows for stressed bystanders |

---

## 02. Overview

Golden Hour is a mobile-oriented Progressive Web App (PWA) and planning system designed for the critical period between a crash being noticed and a victim reaching appropriate emergency care. It helps a bystander capture the situation, share a usable location, answer structured questions, review hospital candidates and follow a guided transport and handover workflow. The system is paired with a planning dashboard that highlights travel-time gaps to suitable care.

Unlike a simple nearest-hospital lookup, Golden Hour is designed around **capability-aware referral logic**, **traceable data** and **clear safety boundaries**. AI is used only for structured observation intake where configured; it does **not** act as the final medical or destination authority.

---

## 03. Problem statement

According to the hackathon theme brief, crash severity in India increased from **21.6 deaths per 100 accidents in 2005** to **36.3 in 2024**. Golden Hour focuses on the emergency-support interval after a crash, where avoidable delay, weak information flow and unsuitable destination choices can worsen outcomes.

### Existing gaps

| Challenge | Why it matters |
|---|---|
| **Nearest hospital ≠ right hospital** | The closest facility may not have the required trauma-related capabilities, leading to delay or a second transfer |
| **Location confusion** | Bystanders may struggle to explain an accident location accurately, especially on highways or in stress |
| **Hospital-data fragmentation** | Capability, designation and service information are often incomplete, inconsistent or difficult to access quickly |
| **Weak connectivity** | A network-dependent solution may fail in exactly the places where emergencies happen |
| **Language and stress barriers** | Bystanders may not communicate clearly under pressure |
| **Poor handover continuity** | Important information is often repeated or lost between bystander, driver, hospital and responders |
| **Lack of planning visibility** | Authorities may not have a corridor-level or statewide view of where access gaps are greatest |

### Target users

- Road-crash victims and families
- Bystanders and first reporters
- 108/112 call-takers and ambulance teams
- Hospital-side receivers and clinicians
- District planners and road-safety authorities

---

## 04. Core innovation

Golden Hour does not position itself as just another emergency-button interface. Its core innovation lies in the combination of multiple systems into one coherent emergency-support workflow.

### What differentiates Golden Hour

- **Capability-aware hospital guidance** rather than distance-only suggestions.
- **Deterministic, explainable logic** instead of an opaque AI-only decision path.
- **Offline-first helper flow** using cached packs and local fallback logic.
- **Voice-first intake with safeguards** for structured observation capture.
- **Two transport paths**: ambulance-assisted and self-transport.
- **Structured handover** for better continuity of information.
- **Planning + response support in one system** through the Gap Map dashboard.
- **Evidence-aware dataset engineering** with validation, provenance and controlled uncertainty handling.

> [!NOTE]
> The intended impact is to reduce avoidable delay and uncertainty. **Golden Hour does not currently claim reduced mortality, real-world clinical effectiveness or live emergency-service integration.**

---

## 05. Key features

| Feature | Description | Highlight |
|---|---|---|
| **Emergency action** | Persistent 108/112 action from the interface | Clearly visible on key screens |
| **Incident intake** | Captures bystander role, location and structured observations | Supports better emergency communication |
| **Voice-first workflow** | Uses configured STT/LLM/TTS adapters for guided observation intake | Natural interaction with safeguards |
| **Manual fallback** | Tap-based or question-based fallback if voice or providers are unavailable | Resilient under failure |
| **Multilingual support** | English, Tamil and Tanglish experience | Accessibility-focused direction |
| **Location capture** | GPS, landmark and kilometre-marker input | Better support for uncertain locations |
| **Hospital directory** | Nearby hospital search and detail views | Data-backed facility visibility |
| **Referral engine** | Progressive search, road ETA checks, candidate-state logic | Transparent hospital evaluation |
| **Way 1 / Way 2 transport** | Ambulance-assisted and self-transport flows | Flexible emergency scenarios |
| **Live navigation support** | Route line, progress and destination context | Supports movement toward care |
| **First-aid support** | Reference-card style guidance with safeguards | Safety-bounded supplementary aid |
| **Structured handover** | Ambulance, driver and clinician-oriented views | Better continuity of information |
| **Offline-first support** | Service worker, cached packs, IndexedDB and event queue | Works better under poor connectivity |
| **Gap Map dashboard** | Corridor and road-access planning view | System-level planning support |
| **Statewide hospital knowledge base** | Versioned Tamil Nadu release with evidence architecture | Strong data-engineering backbone |

### Strong points worth highlighting

- **Transparent, not black-box**
- **Built for stressful real-world reporting conditions**
- **Designed to complement, not replace, official emergency systems**
- **Combines product engineering with data engineering**
- **Scalable foundation for future verified deployments**

---

## 06. Application screenshots

> [!TIP]
> Replace the placeholders below when final screenshots are ready. Store images in `docs/screenshots/` and update the Markdown image links.

| Screen | Preview |
|---|---|
| Home / Landing | <img src="docs/screenshots/01-home.png" alt="Home" width="240"> |
| Emergency details | <img src="docs/screenshots/02-details.png" alt="Emergency details" width="240"> |
| Voice intake | <img src="docs/screenshots/03-voice-intake.png" alt="Voice intake" width="240"> |
| Assessment result | <img src="docs/screenshots/04-assessment.png" alt="Assessment result" width="240"> |
| Hospital candidates | <img src="docs/screenshots/05-candidates.png" alt="Hospital candidates" width="240"> |
| Way 1 workflow | <img src="docs/screenshots/06-way1.png" alt="Way 1" width="240"> |
| Way 2 workflow | <img src="docs/screenshots/07-way2.png" alt="Way 2" width="240"> |
| Navigation | <img src="docs/screenshots/08-navigation.png" alt="Navigation" width="240"> |
| Handover | <img src="docs/screenshots/09-handover.png" alt="Handover" width="240"> |
| Gap Map dashboard | <img src="docs/screenshots/10-gapmap.png" alt="Gap Map" width="480"> |

<!-- Keep screenshots free of real patient data, API keys, restricted source material and sensitive contact details. -->

---

## 07. System workflow

### End-to-end workflow

```mermaid
flowchart TD
    A[Crash noticed / incident reported] --> B[Open Golden Hour]
    B --> C[Choose language + bystander context]
    C --> D[Capture location<br/>GPS / landmark / KM marker]
    D --> E[Voice or manual intake]
    E --> F[Validated structured observations]
    F --> G[Assessment state]
    G --> H[Hospital candidate evaluation]
    H --> I{Transport path}
    I -->|Way 1| J[Ambulance-assisted workflow]
    I -->|Way 2| K[Self-transport workflow]
    J --> L[Navigation / destination tracking]
    K --> L
    L --> M[Structured handover]
    M --> N[Close incident]
```

### Lifecycle summary

1. A bystander starts an incident.
2. The application captures incident context and location.
3. Voice or manual intake records structured observations.
4. Referral logic evaluates hospital candidates.
5. The user follows either the **ambulance-assisted** or **self-transport** path.
6. Navigation and arrival support the journey.
7. Structured handover provides continuity at the destination.
8. The incident is closed with a recorded reason.

> [!IMPORTANT]
> Unknown data stays **unknown**. Golden Hour is designed to surface uncertainty rather than hide it.

---

## 08. System architecture

### High-level architecture diagram

```mermaid
flowchart LR
    subgraph U[Users]
        U1[Bystanders]
        U2[Victims / family]
        U3[Planners / authorities]
    end

    subgraph APP[Application Layer]
        A1[Helper PWA]
        A2[Gap Map Dashboard]
    end

    subgraph CORE[Decision & Service Layer]
        C1[Incident workflow]
        C2[Rule-based referral engine]
        C3[Navigation services]
        C4[Handover services]
        C5[Intake validation]
    end

    subgraph DATA[Knowledge & Data Layer]
        D1[Hospital knowledge base]
        D2[Rules & policies]
        D3[Cached packs / offline data]
        D4[SQLite release DB]
    end

    subgraph EXT[External / Provider Layer]
        E1[OSRM routing]
        E2[OpenStreetMap / Geofabrik]
        E3[Anthropic adapter]
        E4[Sarvam STT / TTS]
        E5[108 / 112 - simulated in current build]
    end

    U --> APP
    APP --> CORE
    CORE --> DATA
    CORE --> EXT
    DATA --> CORE
    APP --> DATA
```

### Architecture explanation

| Layer | Role |
|---|---|
| **Application layer** | User-facing helper PWA and planning dashboard |
| **Decision layer** | Observation validation, deterministic hospital referral, transport workflow and state management |
| **Data layer** | Hospital release data, rules, offline packs, evidence and storage |
| **Service layer** | FastAPI endpoints, incidents, handover, navigation and security controls |
| **External layer** | Routing, map data and optional provider integrations |

> [!NOTE]
> The diagram is intentionally simplified for readability in GitHub. The actual repository contains more granular modules and contracts.

---

## 09. Technology stack

### Stack labels

![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%2B%20TypeScript%20%2B%20Vite-61dafb?style=flat-square)
![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20Python%203.11-009688?style=flat-square)
![Database](https://img.shields.io/badge/Database-SQLite-003b57?style=flat-square)
![Maps](https://img.shields.io/badge/Maps-Leaflet%20%2B%20OpenStreetMap-2e8b57?style=flat-square)
![Routing](https://img.shields.io/badge/Routing-OSRM-orange?style=flat-square)
![AI](https://img.shields.io/badge/AI-Anthropic%20%2B%20Sarvam-purple?style=flat-square)
![Testing](https://img.shields.io/badge/Testing-pytest%20%2B%20Vitest%20%2B%20Playwright-blue?style=flat-square)

| Technology | Responsibility |
|---|---|
| **React 18 + TypeScript + Vite** | Helper app and dashboard user interface |
| **PWA / Service Worker** | Offline-capable application shell and caching |
| **IndexedDB** | Local pack and event storage |
| **Leaflet / React Leaflet** | Maps and dashboard visualisation |
| **Python 3.11+** | Backend logic, data processing and planning pipeline |
| **FastAPI + Uvicorn + Pydantic** | API layer, validation and runtime |
| **SQLite** | Dataset storage and incident-related local data |
| **Anthropic adapter** | Structured observation extraction when configured |
| **Sarvam STT/TTS adapters** | Speech input/output when configured |
| **OSRM + OpenStreetMap** | Routing and road travel estimation |
| **JSON Schema / OpenAPI / YAML** | Contracts, rules and structured configuration |
| **pnpm / pytest / Vitest / Playwright / Ruff** | Dependency management and testing |
| **Docker / Docker Compose / GitHub Actions** | Packaging and CI support |

---

## 10. Hospital knowledge base

### Statewide release summary

The `statewide-001` release is a source-derived Tamil Nadu hospital knowledge base built through a structured data pipeline.

| Metric | Value |
|---|---:|
| Canonical hospital records | **2,569** |
| Districts covered | **38** |
| Raw sources | **9** |
| Registry records processed | **53,522** |
| Records with source-listed coordinates | **743** |
| Records without usable coordinates | **1,826** |
| Capability vocabulary entries | **34** |
| Evidence rows in release JSON | **29,152** |
| Evidence rows in release SQLite | **82,491** |

### Dataset sources

- CMCHIS NK-48 hospital list
- CMCHIS specialty-wise hospital list
- CMCHIS / TPA empanelment list
- MoHFW Clinical Establishments registry PDFs
- Local enrichment research sources used for optional evidence work

### What this dataset does well

- Establishes canonical hospital identities
- Preserves source provenance
- Supports validation and structured uncertainty handling
- Enables release versioning and quality reporting
- Creates a foundation for evidence-aware hospital intelligence

### Current capability limitations

- Coordinates are incomplete
- Capability evidence is not a fully verified statewide operational capability feed
- Real-time availability is not provided
- Redistribution permission remains unresolved for raw sources
- Optional enrichment overlay is separate from the public release flow

---

## 11. Repository structure

```text
Golden-Hour/
├── api/                       # FastAPI application and API entry point
│   └── v2/                    # Referral, incidents, directory, security, routes
├── core_v2/                   # Intake processing, provider adapters and protocols
├── data_v2/                   # Normalisation, identity linking, release validation
├── packages/engine/           # Browser-side deterministic engine and pack logic
├── pipeline/                  # Routing, gap analysis and pack builders
├── config/v2/                 # Observations, questions, rules and policy config
├── contracts/v2/              # OpenAPI, JSON Schema, fixtures and types
├── data/
│   ├── curated/               # Baseline corridor data
│   ├── statewide/             # Raw and released statewide data assets
│   └── out/                   # Generated outputs and databases
├── db/v2/                     # SQLite schema
├── scripts/v2/                # Build, import and validation scripts
├── web/
│   ├── helper/                # Mobile-oriented helper PWA
│   └── dashboard/             # Gap Map dashboard
├── tests/                     # Test suites
├── docs/v2/                   # Design, deployment, safety and data docs
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── pnpm-workspace.yaml
└── README.md
```

---

## 12. Prerequisites

| Requirement | Purpose |
|---|---|
| **Git** | Clone the repository or manage branches |
| **Python 3.11+** | Backend and data tooling |
| **Node.js 20 recommended** | Frontend workspace and builds |
| **pnpm 9.12.0** | JavaScript package manager |
| **Docker / Docker Desktop** | Optional containerised API and OSRM workflow |
| **Modern browser** | PWA, microphone and geolocation testing |
| **Anthropic & Sarvam credentials** | Optional live provider evaluation |

---

## 13. Quick start

### 13.1 Install dependencies

```bash
git clone --branch feature/member-2 https://github.com/Naveena-2377/Golden-Hour.git
cd Golden-Hour

corepack enable
pnpm install

python -m venv .venv
source .venv/bin/activate
# Windows Git Bash: source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]" jsonschema openapi-spec-validator referencing pyyaml pymupdf
```

### 13.2 Start a controlled mock reviewer setup

```bash
cp .env.example .env
```

Use a minimal reviewer-safe `.env`:

```dotenv
SERVICE_MODE=mock
DEMO_MODE=true
ENABLE_REAL_LLM=false
ENABLE_REAL_VOICE=false
CLINICAL_RULES_APPROVED=false
ALLOW_UNSAFE_DEMO_WITH_REAL=false
OSRM_URL=http://127.0.0.1:5000
```

Run the services in separate terminals:

```bash
python -m uvicorn api.main:app --env-file .env --reload --port 8000
```

```bash
pnpm --filter helper dev
```

```bash
pnpm --filter dashboard dev
```

#### Local URLs

| Service | URL |
|---|---|
| Helper PWA | `http://localhost:5173` |
| Gap Map dashboard | `http://localhost:5174` |
| API | `http://localhost:8000` |
| API docs | `http://localhost:8000/docs` |

### 13.3 Rebuild and import the statewide dataset

```bash
python -I scripts/v2/build_statewide_release.py
python -I scripts/v2/import_release.py \
  --release-dir data/statewide/releases/statewide-001 \
  --db-path data/out/golden-v2.db
```

### 13.4 Run local OSRM (when prepared graph files are available)

```bash
docker run --rm -p 127.0.0.1:5000:5000 \
  -v "$(pwd)/data/raw/osm:/data:ro" osrm/osrm-backend \
  osrm-routed --algorithm mld /data/tamil-nadu.osrm
```

---

## 14. Environment configuration

| Variable | Purpose |
|---|---|
| `SERVICE_MODE` | `mock` or `real` runtime mode |
| `DEMO_MODE` | Safety/configuration flag |
| `DATABASE_URL` | SQLite database URL |
| `DATASET_DIR`, `DATASET_VERSION` | Release location and active version |
| `OSRM_URL` | Server-side routing endpoint |
| `HOSPITAL_OVERLAY_PATH` | Optional local enrichment database |
| `INCIDENT_DB_PATH` | Local incident storage path |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | LLM configuration |
| `SARVAM_API_KEY`, `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL` | Voice provider configuration |
| `ENABLE_REAL_LLM`, `ENABLE_REAL_VOICE` | Explicit provider toggles |
| `CLINICAL_RULES_APPROVED` | Clinical gate |
| `ALLOW_UNSAFE_DEMO_WITH_REAL` | Unsafe override flag |
| `CORS_ORIGINS` | Allowed origins |
| `VITE_OSRM_URL` | Browser routing endpoint |
| `VITE_API_BASE` | Browser API base override |

> [!CAUTION]
> Never commit real API keys, credentials or a production `.env` file.

---

### Phone access over Wi-Fi (physical phone)

The laptop serves the site on the local network only. Chrome on a phone allows microphone and GPS only on a secure (https) address, so use the https URL for voice and location.

| Use | URL |
|---|---|
| Laptop | `http://127.0.0.1:8000/` |
| Phone, page only (mic and GPS blocked) | `http://192.168.1.5:8000/` |
| Phone, full features (mic and GPS) | `https://192.168.1.5:8443/` |

The LAN IP is `192.168.1.5` at the time of writing. If the router gives the laptop another IP, run `scripts/start-local.ps1 -LanIp <new IP>`; the certificate is re-issued for that IP.

**One-time setup**

1. Set the Wi-Fi network to **Private** (Settings > Network & internet > Wi-Fi > your network > Network profile type > Private). The firewall rule only applies to private networks. Use Private only on a network you trust.
2. Open PowerShell **as administrator** and run `powershell -ExecutionPolicy Bypass -File scripts/open-lan-firewall.ps1`. It opens TCP 8000 and 8443 for the local subnet on the Private profile only. Windows Firewall stays on. Remove it later with `-Remove`.
3. The certificate is created automatically on first start (`.dev-certs/`, git-ignored). The phone needs only `.dev-certs/golden-hour-local-ca.crt`. **Never copy `golden-hour-local-ca.key`**.

**Android (Chrome)**

1. Copy `golden-hour-local-ca.crt` to the phone (USB, or upload to Google Drive and download it on the phone).
2. Settings > Security & privacy (or Security) > More security settings > Encryption & credentials > Install a certificate > **CA certificate**. Choose the file and confirm the warning.
3. Open `https://192.168.1.5:8443/` in Chrome. The padlock should show no warning.

**iPhone (Safari)**

1. Send `golden-hour-local-ca.crt` to the phone (AirDrop, Mail or Files). Tap it; iOS asks to allow the profile download.
2. Settings > General > VPN & Device Management > the "Golden Hour Local Dev CA" profile > Install.
3. Settings > General > About > **Certificate Trust Settings** > turn on full trust for "Golden Hour Local Dev CA".
4. Open `https://192.168.1.5:8443/` in Safari. Chrome on iPhone uses the same system trust.

**Start and stop**

- Start: `powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1` (add `-Rebuild` after front-end changes)
- Stop: `powershell -ExecutionPolicy Bypass -File scripts/stop-local.ps1`

**Removing the phone trust:** delete the "Golden Hour Local Dev CA" certificate or profile from the phone. To rotate everything on the laptop, delete `.dev-certs/` and start again (the phone then needs the new CA).

### Previewing the phone layout on a laptop

The site is one page served from `http://localhost:8000`, so no separate mobile build exists.
Open it in Chrome, press `Ctrl+Shift+M` (device toolbar), and choose a preset such as iPhone SE (375 px) or Pixel 7 (412 px), or enter 360 x 740 manually.
Geolocation is emulated by DevTools' sensor panel; the mobile checks in `tests/e2e/mobile.live.spec.ts` use Playwright's geolocation override.

## 15. Demonstration guide

### Suggested judge flow

1. Open the **Helper PWA**.
2. Start a fictional incident.
3. Open the **108/112 emergency action** and show that it is simulated.
4. Enter a sample location using GPS, landmark or kilometre marker.
5. Use **voice intake** or **manual fallback**.
6. Review the **assessment state** and **hospital candidate** results.
7. Show both **Way 1** and **Way 2** workflows.
8. Demonstrate **navigation** and **handover**.
9. Open the **Gap Map dashboard**.
10. Explain the dataset and safety boundaries.

### What judges should notice

- Golden Hour is not guessing blindly.
- It keeps official emergency response central.
- It exposes uncertainty rather than hiding it.
- It works as both a product prototype and a planning tool.
- It is built with clear scope, not exaggerated claims.

---

## 16. Engineering approach

<details>
<summary><strong>Referral engine</strong></summary>

The v2 referral engine uses progressive search radii, limited ETA checks and structured candidate states. It distinguishes between documented matches, confirmation-required cases, unavailable facilities, unreachable routes and unknowns. It is designed to fail safely rather than overstate certainty.

</details>

<details>
<summary><strong>Offline functionality</strong></summary>

Golden Hour uses a service worker, cached data packs, IndexedDB and local event handling to preserve important parts of the workflow after the first successful load.

</details>

<details>
<summary><strong>Voice / AI safeguards</strong></summary>

AI is used only for constrained observation extraction and follow-up questioning when enabled. It is not the medical authority, the destination authority or the emergency dispatcher.

</details>

<details>
<summary><strong>Navigation and routing</strong></summary>

Routing is based on OSRM and road-network estimation. It should not be confused with live ambulance-dispatch or fully verified traffic intelligence.

</details>

<details>
<summary><strong>Handover model</strong></summary>

The system produces structured handover outputs for ambulance, driver and clinician views to improve continuity across the journey to care.

</details>

---

## 17. Testing and validation

### Recorded verification baseline

| Suite | Passed | Skipped | Failed |
|---|---:|---:|---:|
| Python + API + core/data/config/contracts/performance | **1,116** | **1** | **0** |

### Recorded performance baseline

| Check | p50 | p95 | Budget |
|---|---:|---:|---:|
| Nearby hospital search | 40.3 ms | 50.9 ms | 300 ms |
| Hospital detail lookup | — | 32–35 ms | — |
| Referral evaluation | 215–241 ms | 303–311 ms | 910 ms |
| Health endpoint | 13 ms | — | — |
| Statewide offline pack | 275,388 bytes | — | 500,000 bytes |

### Useful verification commands

```bash
SERVICE_MODE=mock OSRM_URL=http://127.0.0.1:5000 PYTHONPATH=. \
  python -m pytest tests/python tests/api_v2 tests/core_v2 tests/config_v2 \
  tests/contracts_v2 tests/data_v2 tests/integration tests/performance \
  -m "not live" -q -p no:cacheprovider

pnpm -r test
pnpm --filter helper build
pnpm --filter dashboard build
python scripts/v2/validate_vocab.py
```

> [!NOTE]
> These are engineering benchmarks and recorded team results. They are **not** clinical validation or proof of real-world emergency effectiveness.

---

## 18. Safety and privacy

- No diagnosis claim
- No live ambulance dispatch claim
- No live bed-availability claim
- No claim of autonomous destination authorisation
- 108/112 integration is simulated in the current build
- Provider keys remain server-side
- Logs are privacy-bounded
- Contact leakage checks are part of the data process
- Public screenshots and demos must not include sensitive or restricted data

### Safety boundaries

Golden Hour is designed to **assist communication and structured decision support**, not to override professional emergency or clinical judgement.

---

## 19. Current limitations

| Area | Limitation |
|---|---|
| Clinical review | No completed named clinical approval in this build |
| Official integrations | 108/112 and other emergency workflows are not live integrations |
| Real-time readiness | No real-time hospital readiness or bed feed |
| Dataset completeness | Many facilities lack verified coordinates or complete capability detail |
| Speech and language | Live providers and multilingual quality still need deeper field validation |
| Offline scope | Not all server-dependent functions are available offline |
| Deployment | No production authentication or approved real-world deployment |
| Licensing | Source redistribution permissions are unresolved |
| Validation scope | Engineering tests exist, but real-world clinical outcome validation does not |

---

## 20. Future scope

### Near-term scope

1. Improve verified hospital-detail coverage.
2. Enrich emergency contact and facility capability evidence.
3. Strengthen statewide UI integration with the v2 backend.
4. Expand field testing under controlled scenarios.
5. Improve Tamil/Tanglish review and accessibility testing.

### Scalable future directions

1. **Authorised 108/112 ecosystem integration** for more structured emergency coordination.
2. **Real-time bystander first-aid video guidance** while waiting for professional response, after clinical approval.
3. **Richer live facility-status inputs** such as selected readiness indicators where permitted.
4. **More accurate route intelligence** with stronger real-time transport awareness.
5. **District and statewide policy dashboards** for broader emergency-care planning.
6. **Expansion beyond one geography** with portable data-pack architecture.
7. **Pilot deployment with governance** after clinical, legal and operational approvals.

> [!IMPORTANT]
> The items above are **future scope / scalability directions**, not claims about the current implemented build.

---

## 21. References and licences

### Data and research references

- Road Safety Innovation Challenge & Hackathon 2027 theme brief
- CMCHIS NK-48 hospital list
- CMCHIS specialty-wise hospital list
- CMCHIS / TPA empanelment sources
- MoHFW Clinical Establishments portal
- TAEI and related emergency-care references used in research
- IFRC first-aid guidance references where applicable
- Golden Hour internal PRD, architecture and submission files

### Software and platform references

- React
- Vite
- FastAPI
- SQLite
- Leaflet
- OpenStreetMap
- OSRM
- Anthropic
- Sarvam AI

### Licensing note

No standalone repository `LICENSE` file was confirmed in the supplied ZIP. Third-party tools retain their own licences. Raw-source redistribution permissions for hospital data remain unresolved; avoid public redistribution of restricted source assets without permission.

---

## 22. Team

### Atomic Coders

| Member | Contribution |
|---|---|
| [Naveena B](https://github.com/Naveena-2377) | Frontend development and user experience |
| Komugi S | Dataset preparation and data-related engineering |
| Loujan B | Core engine, system logic and overall project integration |
| Magesh Anand U | Backend development and API-side work |

---

<div align="center">

## **Golden Hour**
### *Emergency support that aims to make the path to care clearer, faster and more resilient.*

**Built by Atomic Coders**

</div>

## Run locally (Windows)

One URL runs the whole website: the API, the phone app and the Gap Map.

    powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1

Add `-Rebuild` after changing the front-end code. Stop everything with `powershell -ExecutionPolicy Bypass -File scripts/stop-local.ps1`. For hot-reload development, use `-Dev` (phone app on :5173, dashboard on :5174, both proxying the API).

| Page | URL |
| --- | --- |
| Website (phone app) | http://127.0.0.1:8000/ |
| Gap Map dashboard | http://127.0.0.1:8000/gaps/ |
| API docs | http://127.0.0.1:8000/docs |

Provider keys live only in `api/.env` (git-ignored); the start script never prints them. Hospital data in the served pack is **provisional**: coordinates and details are unverified (`designated_not_verified`) and are labelled as such. Vakyam speech generations cost credits; the speech cache avoids regenerating identical phrases.

Tests:

- Backend: `.venv/Scripts/python.exe -m pytest -q`. A data guard fails the run if a test changes `data/out/gaps` or `data/out/packs`.
- Helper and dashboard: `pnpm --filter helper test`, `pnpm --filter dashboard test`, `pnpm --filter helper build`.
- Offline browser (preview build, no API): `pnpm e2e`.
- Live browser (needs the website running): `pnpm e2e:live`. Speech is blocked there, so it spends no credits.
- Live audio (spends Vakyam credits, opt-in): `pnpm e2e:audio` with `LIVE_TTS=1`.
