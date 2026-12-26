# Golden Hour 2.0 — Design specification (prototype)

Source of truth: `docs/v2/Design Reference.png` (five screens: Home, Emergency Details, Voice Assistant, Recommended Care, Live Navigation). Where this file and the image differ, follow this file and say so in the commit message.

Status: prototype. No clinical or operational reviewer exists for this build. Every screen that shows hospital or readiness information must label it as documented-in-source, unknown, or demo data, as described in section 6.

## 0. Redesign of 2026-12-26 (current)

Source of truth for this redesign: the reference image "Golden Hour Emergency Care Dashboard" (copy in `data_v2/`). It overrides the earlier palette and layout notes below where they differ.

- Palette (tokens in `web/helper/src/styles/tokens.css`, `web/dashboard/src/styles/tokens.css`): page `#F3F6FC`, surface `#EFF4FD`, ink `#0B1F44`, navy `#071A3D` / `#1B4F85`, grey text `#5A6B85`, line `#D9E2F0`. Pastel tiles: blue `#D3E6FC`, rose `#FDEAEE`, amber `#FEF0DC`, violet `#EAE6FD`.
- Red (`#D8242C` / `#C81E26`) is still reserved for emergency actions only.
- Cards use a 24 px radius. The navigation is a white floating pill, centred.
- Hero: a navy panel with a cropped illustration (`web/helper/public/art/hero-scene.png`, cropped from the reference). This overrides the old "no hero image" rule in section 4.1. The illustration is decorative (`alt=""`) and contains no text.
- Not added: the reference's "Every Minute Matters" headline, the "12 min / 3.2 km / Route Clear" stats strip and extra feature cards. They would be new copy or dummy data. The existing copy is kept.
- The Gap Map (`/gaps/`) uses the same navy header and pill navigation. Its data, filters and logic are unchanged.

## 1. Look and feel

- Apple-style: white is the dominant surface, black is the ink and primary control colour, red is reserved for emergency actions only.
- Rounded corners everywhere. Cards 20–24 px radius, buttons and chips fully round (pill), inputs 14 px.
- Soft layered shadows, never hard borders for cards. Example elevation: `0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.08)`.
- Generous whitespace. Screen padding 20 px. Section gap 16–24 px.
- Typography: system stack `-apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Noto Sans Tamil", "Noto Sans", system-ui, sans-serif`. Tamil text must use the Tamil-capable fallback.
  - Display: 40–44 px, weight 700, line-height 1.05, tracking -0.02em (e.g. "Every second matters.").
  - Title: 24–28 px, weight 700. Card title: 17–18 px, weight 600. Body: 15–16 px, weight 400, grey-600 secondary text.

- Do not reproduce the phone chrome shown in the reference mockups: no status bar, clock (e.g. 9:41), signal, Wi-Fi, battery, notch or device frame. The app is the web page content only; the browser or OS draws its own status bar.

## 2. Colour tokens (sampled from the reference)

| Token | Value | Use |
|---|---|---|
| `--gh-white` | `#FDFCFD` | Screen background |
| `--gh-surface` | `#F5F6F6` | Grouped cards, sheet background, quick-action tiles |
| `--gh-surface-2` | `#F3F3F3` | Map chrome, input background |
| `--gh-ink` | `#1B1B1A` | Primary text, primary buttons, active nav capsule text |
| `--gh-ink-2` | `#222222` | Route line on map |
| `--gh-grey-600` | `#6B6B6B` | Secondary text (verify contrast ≥ 4.5:1 on white) |
| `--gh-line` | `#E6E6E6` | Hairlines and radio outlines only |
| `--gh-red` | `#DB090D` | Emergency primary: Start emergency assistance, Call 108 |
| `--gh-red-2` | `#E32C35` | Badges (Recommended), mic button |
| `--gh-red-text` | `#DD0000` | ETA numbers in red |
| `--gh-red-tint` | `#FEF8F9` | Background behind an emergency row or sheet |
| `--gh-green` | `#1E8E3E` | Check marks for documented items only |

Rules:
- Red is never used for decoration, headings, links or non-emergency buttons.
- Black buttons are the default action (e.g. Continue).
- Contrast: body text ≥ 4.5:1; large text ≥ 3:1; red button text is white on `#DB090D` (≥ 4.5:1 required, verify).

## 3. Navigation bar (the signature element)

- Floating, not edge-to-edge: a black pill, inset 16 px from the sides and 12 px above the home indicator, radius 999 px, height 64 px, soft shadow.
- Four items: Home, Map (Hospitals), Records (Report), Profile.
- The active item is a white capsule that is wider than the other items (about 1.6×), with the black icon inside; inactive icons are white at 60% opacity. The capsule animates between items (section 5).
- The emergency bar (Call 108) is not part of this nav and must stay visible on every screen, including while listening or navigating.

## 4. Screens (match the reference layout)

1. **Home (landing)** — STATUS: PENDING OWNER APPROVAL. The landing image must NOT be used in the app until the project owner approves it. Until then the Home screen shows no hero image. The text below describes the layout to use after approval. The hero is the landing image `docs/v2/design/Landing Page Reference.png` (1448×1086, monochrome: white curved wave across the sky, grey Tamil temple gopuram skyline in mist, white ambulance with a red roof light bar and red cross on a grey road). Use it as a full-bleed hero at the top of the screen, cropped to keep the ambulance and the temple visible on 360–430 px widths. Export it as WebP (about 300 KB or less) into `web/helper/public/landing/`. Keep the image's own colours; do not recolour it. The text sits in the light upper-left area of the image: wordmark "Golden Hour" (top left) and language chip "English ▾" (top right, Tamil and Tanglish options). Display headline "Every second matters." in ink, subline "Get immediate help, the right hospital, and faster care — across Tamil Nadu." Primary CTA full-width red pill "Start emergency assistance →" below the hero. Two cards in a row: "Call 108" (red phone icon, opens the dialler) and "Find Hospitals". Red appears on the hero only in the ambulance light and cross; the landing screen's UI red is limited to the CTA and the Call 108 card icon.
2. **Emergency details** — back chevron. Headline "Let's get started." Card "Emergency contact status" with three radio rows: "I'm with the patient" (selected, red check), "I'm reporting for someone else", "I'm not with the patient". Card "Accident location" showing the current GPS landmark, chevron to change. Row "Preferred language" with a Tamil dropdown. Full-width black pill "Continue →".
3. **Voice assistant** — title "Voice Assistant". A large red mic in a circle with concentric soft halos. Waveform bars on the left and right of the mic, driven by live microphone level when listening. Caption "Listening…" and helper text. Card "Live transcript" with a red "● Live" pill and quoted partial text. Quick actions row of three tiles: Share location, Add photo, Add details. Bottom: red rounded-square stop button.
4. **Recommended care** — title "Recommended care" with one line of subtitle. Hospital card: icon, name, a small red "Recommended" badge, a line of facts, then ETA (red number) and distance (black). "Why this hospital?" box with check items. "Other nearby hospitals" list rows with ETA and distance and chevrons. Full-width red "Call 108 (Emergency)" pill at the bottom.
5. **Live navigation** — full-bleed map (section 7). Floating round controls on the map: layers, recenter. Bottom sheet (white, 28 px top radius, drag handle) showing "12 min" in red, "(5.8 km)", "To <destination>". Three action buttons: Route (black filled, active), Hospital, Report. Red "Call 108 (Emergency)" pill.

## 5. Motion (specialised, not default)

- Use one motion vocabulary: spring-like curves `cubic-bezier(.2,.8,.2,1)` for enter/move (320–420 ms), `cubic-bezier(.4,0,.2,1)` for fades (180–220 ms). Never the browser default `ease`.
- Only transform and opacity animate (no layout animation of width/height except the nav capsule, which uses transform).
- Nav capsule slides with a 400 ms spring curve and a slight overshoot of 2%.
- Voice waveform bars respond to real microphone amplitude (AnalyserNode RMS), smoothed with an attack of 60 ms and release of 240 ms. Halos pulse at 1.6 s. No fake looping animation when the mic is off.
- Bottom sheet uses pointer-drag with rubber-band resistance and snap points.
- `prefers-reduced-motion: reduce` disables halos, parallax and sliding; state changes become opacity-only.

## 6. Labelling and safety rules that override the picture

- "Emergency specialists on duty", "Trauma care unit available", "Closest with fastest arrival" are claims. Show each one only when the source record documents it, and label it "documented in source, not live-verified". Otherwise show "unknown" in grey.
- ETA and distance are road estimates from the routing service. If routing is unavailable show "ETA unavailable". Never show a straight-line distance as an ETA.
- Recommended badge only when the referral result is `candidates_found` for that hospital and the result carries the mock/demo flag when applicable.
- A visible DEMO / PROTOTYPE chip sits in the header whenever demo mode is on (it is on for this build). Do not remove it.
- Call 108 is never gated behind login, network, or any other screen state. It is always visible, but in this prototype it never dials a real number.
- Pressing Call 108 (or 112, or any hospital call button) opens a popup, not the dialler. The popup says: "This is a simulation. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised." It has one button, "Understood", that closes it. No tel: link is used anywhere in the app for emergency numbers or hospital numbers in this build.
- The popup is the only emergency-call behaviour. Do not add a real call fallback.

## 7. Map

- Use the standard OpenStreetMap raster tiles exactly as published. Do not apply CSS filters, grayscale, invert, hue shifts, or custom recolouring. The map must look like its natural colours.
- Route line: `--gh-ink-2`, 6 px, round caps. Destination pin in red. Current position: blue dot with accuracy circle (this is the one standard map-location convention; keep it small).
- Offline pack and tile caching are a later step; the online map is the baseline.

## 8. Live tracking and voice (behaviour)

- Location: request permission on Home or at navigation start, not on app open. Use `watchPosition` with high accuracy. Show accuracy (m) and last-fix age. Warn when accuracy > 50 m or the fix is older than 15 s. Stop tracking when navigation closes.
- Voice: mic via `getUserMedia`, level meter via AnalyserNode. Text fallback is always available. Transcript and proposed observations come from the voice service; while the backend is unavailable, use the mock voice client and label it.
- Speech output is optional; never block the emergency controls on it.

## 9. Accessibility

- Touch targets ≥ 44 px. Focus rings visible. Labels for icon buttons. Tamil and English strings for every control.
- Test layout at 360×800 and 390×844 mobile sizes.
