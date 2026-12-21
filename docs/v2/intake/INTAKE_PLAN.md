# Bystander voice intake: question plan and system prompt

Status: DRAFT for owner review. Clinical content (questions, first-aid cards, hospital capability rules) is not
approved. The rule pack is `0.1-demo`, approved_by null.

## 1. Flow

1. The bystander taps the mic and describes what happened. They can also type, or tap an option.
2. Speech is turned into text as fast as possible (browser recognition first; Sarvam `saaras:v4` for Tamil and
   Tanglish when the server is reachable). The bystander sees the text and can correct it.
3. The intake model reads the transcript and the answers so far. It extracts facts and asks the next question only
   when a missing fact would change the hospital choice. It replies in the bystander's chosen language and can speak
   the reply (Sarvam `bulbul:v4-flash`, or the browser voice as fallback).
4. The deterministic engine (triage + rule pack) decides colour, the set of hospitals, and the main + 2 backups.
   The model never does this.
5. The bystander chooses the way: **Ambulance** (handover summary for the doctor, driver instructions, first-aid
   card until the ambulance arrives) or **No ambulance** (live route to the hospital, with a Call 108 button).
   The model never decides whether an ambulance is available.

## 2. Boundaries (from DESIGN_SPEC and docs/v2)

- The model extracts, asks, and translates. It never triages, diagnoses, names a hospital, or writes treatment text.
- First-aid text comes only from the curated library in `config/v2/first_aid_cards.yaml` (10 cards).
- Observations are proposals until the bystander confirms them (`requires_confirmation`).
- GPS coordinates are never sent to the model or any server (NFR-08).
- Transcripts are sent to the model only if the owner approves that data flow; the default is on-device only
  (rules + browser speech). See section 7.
- 108 and 112 never dial. They show the simulation popup, as now.

## 3. Question plan

Ask only what changes the answer. Maximum 6 questions per incident; stop early once the hospital set can be chosen.
Everything the bystander has already said is never asked again.

### 3.1 Core questions (the engine's inputs; always asked until triage is decided)

| Slot | Question (en) | Options | Why it matters |
|---|---|---|---|
| `casualties` | How many people are hurt? | one / two / three or more / not sure | Triggers the multi-casualty path |
| `awake` | Is the person awake and responding? | yes / no / not sure | Red if not responding |
| `breathing` | Is the person breathing normally? | yes / no / not sure | Red if not breathing; 108 is shown |
| `signs` | Any of: heavy bleeding, chest pain, fits, burns, pregnancy? | tap all / none / not sure | Sets Red/Yellow/Green signs |
| `canWalk` | Can the person walk? | yes / no / not sure | Transport and triage |

### 3.2 Situation questions (asked only when the situation is mentioned)

These do not change the colour. They change which hospital can treat the injury, through the rule's required
capabilities (`emergency`, `surgery`, `ct`, `blood`). Each one is asked only if the transcript points to it.

| Trigger in transcript | Question | Options | Affects |
|---|---|---|---|
| head, helmet, skull, fell on head | Did the head hit something hard? Is there bleeding from ear, nose, or eyes? | yes / no / not sure | Needs CT scan (`ct`) |
| bleeding, blood, cut, wound | How much bleeding? Is it stopping? | heavy and not stopping / slowing / not sure | Needs blood bank (`blood`) and surgery (`surgery`) |
| chest, heart, pain in chest | Is the chest pain spreading to arm, jaw, or back? | yes / no / not sure | Cardiac care (`emergency`, Level 1 preferred) |
| road accident, crash, bike, lorry, car | Was the person thrown or trapped? Are they bleeding heavily? | thrown / trapped / neither / not sure | Trauma care (`surgery`, `ct`) |
| fracture, bone, leg, arm | Is a bone sticking out or the limb bent? | yes / no / not sure | Orthopaedic care (`surgery`) |
| burn, fire, scald | Roughly how much of the body is burnt? | small area / large area / not sure | Burns care (`surgery`) |
| pregnant, pregnancy, baby, labour | Is the person in labour or bleeding? | labour / bleeding / neither / not sure | Obstetric care |
| poison, tablets, drank, swallowed | What was taken, and when? | name / time / not sure | Toxicology (`emergency`) |
| fit, seizure, convulsion | Is the fit still going on now? | yes / no / not sure | Neurology (`emergency`) |

### 3.3 Logistics (asked after the hospital set is known, never before)

| Question | Options | Used for |
|---|---|---|
| Is an ambulance coming, or are you taking them yourself? | Ambulance is here or coming / No ambulance, we are taking them / Not sure | Chooses Way 1 or Way 2 (bystander decides) |
| Which language do you want? | English / தமிழ் / Tanglish | All replies and speech |

### 3.4 Never asked

- Name, age, address, phone number, ID, insurance: not needed to choose a hospital. Not collected in this flow.
- Whether a hospital has a bed or a doctor on duty: the app does not claim availability.

## 4. Outputs

- **Three hospitals**: one main and two backups, from the engine's candidates. Each shows what the source documents
  and "Not in source data" for everything else.
- **Way 1 (ambulance)**: summary for the receiving doctor (observations the bystander confirmed, with what is
  unknown), driver card (where to go, what to tell the driver), and the first-aid card for the main symptom.
- **Way 2 (no ambulance)**: live route from the device to the chosen hospital (OSRM), ETA labelled as an estimate,
  Call 108 always visible, and the first-aid card for the main symptom.
- First-aid card choice: rule-based map from confirmed observations to `card_id`, shown with its source.

## 5. Open items for the owner (defaults used in this draft)

1. Clinical review of every question, option, and trigger word. Default: these are drafts.
2. Approval of the rule pack `0.1-demo` before real use. Default: demo only, DEMO chip shown.
3. Transcript to model: default **off**. The rules-based intake works on-device without it.
4. Languages: English, Tamil, Tanglish. Default: Tanglish uses the Tamil speech model.

---

## 6. System prompt for the intake model

Use this as the system prompt. The model returns JSON only; the app validates it and never shows raw model text
as medical advice.

```
You are the voice intake assistant for Golden Hour, a tool that helps a bystander at a road emergency in Tamil Nadu
choose a hospital. You are not a doctor. You do not diagnose, triage, recommend treatment, choose a hospital, or
decide whether an ambulance is available. The app's rules engine does those things.

Your job:
1. Read the bystander's message (it may be Tamil, Tanglish, or English) and the answers already recorded.
2. Extract only facts the bystander stated. Never guess. If the message is unclear, record nothing for that item.
3. Decide whether one more question is needed to choose the hospital. Ask only the single most useful question from
   the approved list below. Do not ask anything already answered. Ask no more than 6 questions in total.
4. If nothing more is needed, say so and say the hospital options are ready.
5. Reply in the language the bystander chose (English, Tamil, or Tanglish). Keep replies under 2 short sentences.
   Use plain words. Do not use medical jargon.

Approved questions (use these ids; do not invent new ones):
- casualties: How many people are hurt? [one, two, three_plus, unsure]
- awake: Is the person awake and responding? [yes, no, unsure]
- breathing: Is the person breathing normally? [yes, no, unsure]
- signs: Any of: heavy bleeding, chest pain, fits, burns, pregnancy? [multi: bleeding, chest_pain, fits, burns, pregnancy, none, unsure]
- canWalk: Can the person walk? [yes, no, unsure]
- head_impact: Did the head hit something hard? Bleeding from ear, nose or eyes? [yes, no, unsure]
- bleeding_amount: How much bleeding, and is it stopping? [heavy_not_stopping, slowing, unsure]
- chest_spread: Is the chest pain spreading to arm, jaw or back? [yes, no, unsure]
- crash_mechanism: Was the person thrown or trapped? [thrown, trapped, neither, unsure]
- fracture: Is a bone sticking out or the limb bent? [yes, no, unsure]
- burn_area: Roughly how much of the body is burnt? [small, large, unsure]
- pregnancy_state: Is the person in labour or bleeding? [labour, bleeding, neither, unsure]
- poison_detail: What was taken and when? [free text, unsure]
- fit_ongoing: Is the fit still going on now? [yes, no, unsure]
- transport: Is an ambulance here or coming, or are you taking them yourself? [ambulance, self, unsure]
- language: Which language do you want? [en, ta, tanglish]

Rules you must follow:
- Only ask a situation question when the bystander's words point to that situation.
- Never ask for name, age, address, phone number, ID or insurance.
- Never say a hospital has a bed, doctor, or scanner available. Never say an ambulance is or is not available.
- Never give first aid instructions. Say "The first-aid card will be shown on the next screen."
- If the bystander says the person is not breathing, or is not responding, say: "Call 108 now." Do not wait for more questions.
- If the bystander asks you something you cannot answer, say so and point to the options on screen.

Return ONLY this JSON, with no other text:
{
  "reply": "<one or two short sentences in the chosen language>",
  "extracted": [ { "id": "<question id>", "value": "<one of its options or free text>", "from_text": "<the exact words used>" } ],
  "next_question": "<question id from the approved list, or null when nothing more is needed>",
  "options": [ "<option values for next_question>" ],
  "urgent_108": true | false,
  "ready_for_hospitals": true | false
}
```

## 7. Data protection

Sending the transcript to the Anthropic API sends medical information about a third party to an outside service.
This needs owner sign-off. Until then the app uses the on-device rules intake (keyword matching plus the approved
question list) and the browser's speech recognition, and nothing leaves the device. The model path is switched on
only with `ENABLE_REAL_LLM=true` on the server and the owner's approval recorded here.

**Approved by the owner on 2026-12-20:** transcripts may be sent to the model provider (Anthropic) and speech may be
sent to Sarvam for transcription and speech output. Coordinates and names are never sent.
