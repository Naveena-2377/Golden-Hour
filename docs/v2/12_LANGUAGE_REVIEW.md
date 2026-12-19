# 12. Language review: Golden Hour 2.0 Tamil and Tanglish strings

## Scope and status

- **This review is linguistic consistency only.** It checks terms, spelling, register, mixed scripts, untranslated English, numerals and units. It is not a translation quality review.
- **Tamil and Tanglish strings remain UNREVIEWED by a native speaker.** Nothing below approves them.
- **Native-speaker review and clinical review are required before real-world use.** Safety wording (MOCK RULE, NOT CLINICAL; "not EMS-confirmed"; the question bank) needs both.
- Suggested text is a starting point for the native speaker. It is not a replacement approved by anyone.
- Files reviewed: `web/helper/src/i18n/v2.ts` (210 keys in each of en, ta, tg), `config/v2/questions.yaml` (6 questions). Unit strings in `web/helper/src/nav/strings.ts` and `config/i18n/{en,ta}.json` were checked because ETA and distance units depend on them.
- No `web/helper` file was edited. `config/v2/questions.yaml` was not edited: no finding was a clear typo.

## Summary

- 24 findings: 5 high, 15 medium, 4 low. Three further rows (F25 to F27) record items checked and found consistent, and need no change.
- Top five (by risk to a user reading the screen):
  1. F01: `questions.yaml` Q_LIMB_INJURY (Tanglish). "illa" means "no", so "Kai illa kaal" reads as "no hand or leg".
  2. F11: Tamil `profile.rules` and `referral.engineRule`. The safety disclaimer is left in English inside Tamil.
  3. F03: Tamil and Tanglish `details.location` says "accident location" while the rest of the app says "incident location".
  4. F07: Tamil `way2.adviceSub` says the person "consulted" about the destination, not "recommended" it.
  5. F02: Tanglish `profile.build` uses "illa" as "or", so "Clinical illa operational reviewer illa" is ambiguous.

## Findings

Priority: H = high (could mislead a user about safety, role, or data), M = medium (inconsistent term or register), L = low (spelling or polish).

| ID | Pri | Location | Current text | Issue | Suggested text (for native review) |
|---|---|---|---|---|---|
| F01 | H | `config/v2/questions.yaml` Q_LIMB_INJURY, tanglish prompt | "Kai illa kaal la kaayam irukka?" | "illa" means "no" in Tanglish (used as "No" in every option). The sentence reads as "no hand or leg injury", the opposite of the Tamil "கை அல்லது கால்". | "Kai alladhu kaal-la kaayam irukka?" |
| F02 | H | `v2.ts` tg `profile.build` | "Prototype build. Clinical illa operational reviewer illa." | Same "illa" ambiguity. "or" is missing, so the sentence reads as "not clinical, not operational". | "Prototype build. Clinical reviewer illa, operational reviewer-um illa." |
| F03 | H | `v2.ts` ta `details.location`; tg `details.location`; en `details.location` (for reference) | ta "விபத்து இடம்"; tg "Accident location"; en "Accident location" | "Accident" (விபத்து) is used here, but the rest of the app uses "incident" (`ho.location`, `voice.locationLine`, `details.original`, and ta `சம்பவ இடம்`). The app's data model is "incident". | ta "சம்பவ இடம்"; tg "Incident location"; en "Incident location" |
| F04 | M | `v2.ts` ta `details.continue` | "தொடரு" | Looks truncated. Informal imperative that does not match the polite forms used elsewhere on the same screen. | "தொடரவும்" |
| F05 | M | `v2.ts` tg `report.start` vs tg `landing.start` | "Emergency help start pannu" vs "Emergency help-ah thodangu" | Same action ("start emergency help") uses two different Tanglish verbs. ta uses "தொடங்கு" for both. | "Emergency help-ah thodangu" (both keys) |
| F06 | M | `v2.ts` tg `nav.call108` vs tg `bar.call108`, `landing.call108` | "Call 108 (Emergency)" vs "108 Call pannu" | Same 108 action with a different word order and English-only label. The other two keys are Tanglish. | "108 Call pannu (Emergency)" |
| F07 | H | `v2.ts` ta `way2.adviceSub` | "இலக்கை ஆலோசித்தவர். நேரத்துடன் பதிவாகும்." | "ஆலோசித்தவர்" means "the one who consulted" (someone who was asked for advice), not "the one who advised". The sense should be the person who recommended the destination. | "இலக்கைப் பரிந்துரைத்தவர். நேரத்துடன் பதிவாகும்." |
| F08 | M | `v2.ts` ta `way1.candidates` | "மருத்துவமனை வேட்பாளர்கள்" | "வேட்பாளர்" means election candidates. Reads wrongly for hospitals. | "பரிசீலிக்கப்படும் மருத்துவமனைகள்" |
| F09 | M | `v2.ts` ta `obs.revision`, `obs.revisionHint`, `ho.sub`, `ho.rev` | "திருத்தம் {n}"; "திருத்தம் புதிய திருத்த எண்ணை உருவாக்கும்" | "திருத்தம்" (correction) is used for "Revision" as well. `obs.correct` uses "திருத்து" for the correction action, so "revision" and "correction" are blurred. | Revision: "பதிப்பு {n}". Hint: "திருத்து என்பது புதிய பதிப்பு எண்ணை உருவாக்கும். பழைய பதிப்புகள் ஏற்கப்படாது." (native check) |
| F10 | M | `v2.ts` ta `bar.demo` | "DEMO" | Other Tamil demo labels use "டெமோ" (`evidence.demo`, `landing.findSub`, `profile.demo`). | "டெமோ" |
| F11 | H | `v2.ts` ta `profile.rules` and `referral.engineRule` | "மதிப்பீட்டு விதிகள் MOCK RULE, NOT CLINICAL."; "பயன்படுத்தப்பட்ட விதி (MOCK RULE, NOT CLINICAL)" | Safety disclaimer left in English inside Tamil. A Tamil reader gets no Tamil meaning of "NOT CLINICAL". The other Tamil mock labels use "மாதிரி" (`way1.mockNote`, `voice.capLive`). | "மதிப்பீட்டு விதிகள் மாதிரி விதி (MOCK RULE), மருத்துவ விதி அல்ல." Native and clinical review required. |
| F12 | L | `v2.ts` ta `voice.mockPill` | "MOCK VOICE" | Tamil keeps "MOCK" in English here, but uses "மாதிரி" for mock elsewhere. | Keep "MOCK VOICE" as a technical tag, or use "மாதிரி குரல்". Pick one rule and apply it to all mock labels. |
| F13 | M | `v2.ts` ta `eta.pack` | "தொகுப்பிலிருந்து மதிப்பீடு, நேரடி வழித்தடம் அல்ல" | "வழித்தடம்" is a third word for route, next to "வழி" (`nav.route`) and "வழிசெலுத்தல்" (live navigation). "Live routing" is the concept here. | "தொகுப்பிலிருந்து மதிப்பீடு, நேரடி வழிக் கணக்கீடு அல்ல" |
| F14 | M | `v2.ts` ta `way1.instructionNote` vs ta `way1.source`, `way2.destSub` | "இது சரிபார்க்கப்பட்ட EMS உறுதிப்படுத்தல் அல்ல." vs "EMS உறுதி இல்லை" and "EMS உறுதி செய்த" | "Confirmation" is rendered two ways ("உறுதிப்படுத்தல்" and "உறுதி"). | "பயனர் பதிவு செய்தது. EMS உறுதி இல்லை." (same wording as `way1.source`) |
| F15 | M | ta `way1.instructionTitle`, `way1.instructionBy`; ta `way2.adviceTitle`, `nav.hospitalAdvice` (cross-screen) | "இலக்கு பற்றிய அறிவுறுத்தல்" vs "EMS ஆலோசனை" | The same role (who sets the destination) is called "instruction" on the Way 1 screen and "advice" on the Way 2 screen. English is also split ("Destination instruction" vs "EMS advice"). | Use one term. Suggest "ஆலோசனை" for both, or "அறிவுறுத்தல்" for both (native to choose). Update en and tg to match. |
| F16 | M | ta `details.continue`, `details.back` vs `details.sub`, `landing.start`, `closed.new`, `report.start` (register) | "தொடங்கு" and "தொடரு" (informal) vs "சொல்லுங்கள்", "தட்டுங்கள்", "பதிவு செய்யுங்கள்" (polite) | The app mixes informal imperatives and polite "-ங்கள்" imperatives. For a public emergency app, one register should be chosen. | Native reviewer to choose one register for all action labels (suggest polite "-ங்கள்" or "-க்கவும்"). |
| F17 | M | tg, 100 of 210 values are identical to en. Many are acceptable (language names, placeholders), but most of the rest are English labels. Examples: `landing.headline`, `details.language`, `details.location`, `hospitals.gov`, `hospitals.private`, `referral.emergency`, `claim.trauma`, `way2.professional`, `ho.driver`, `stage.*` | "Every second matters."; "Preferred language"; "Government"; "Private" | Not all of these are untranslated by mistake. Some are accepted loanwords ("ETA", "Route", "Hospital", "Handover"). But the tg column is mostly English labels, so the "Tanglish" setting shows English. | Decide the policy: romanise the labels or keep an agreed loanword list. Examples: "Ovvoru nodiyum mukkiyam." (headline), "Virupa mozhi" (preferred language), "Arasu" / "Thaniyaar" (government / private). Native review. |
| F18 | M | `v2.ts` tg `landing.safety` | "Safe-ah iru. Aabathu illaina patient-ai nagarthaadhe." | Accusative written "-ai" here, "-ah" everywhere else in tg ("Hospital-ah", "Destination-ah", "Location-ah"). | "patient-ah nagarthaadhe" |
| F19 | M | `v2.ts` tg `way1.instructionHint`, `way1.instructionRecord`, `details.change`, `way1.instructionCancel`, `obs.cancel` | "maatha", "maathu", "maatadhu", "Mathaama" | "change" is spelled three ways (maatha / maathu / maatadhu), and "Mathaama" vs "Maathaama" for "as it is". | Button labels: "maathu". Keep one spelling for "maathaama" across `obs.cancel` and `way1.instructionCancel`. |
| F20 | L | `v2.ts` tg `sim.body108`, `sim.body112`, `sim.bodyHospital`, `details.original`; tg `voice.caption`, `voice.photoNa`, `voice.capUnsupported`, `ho.rev` | "Idhu oru simulation"; "Indha build-la" | "this" spelled both "Idhu" and "Indha" (4 each). | Pick one spelling across tg, for example "Idhu" everywhere. |
| F21 | L | `questions.yaml` tanglish prompts (Q_BREATHING, Q_CHEST_PAIN, Q_LIMB_INJURY, Q_PREGNANCY) vs `v2.ts` tg | "Patient ku moochu", "Patient pregnant ah irukkaanga?", "kaal la" vs "Patient-ku", "Source-la", "Pack-la" | Case markers and compounds are spaced in the question bank ("ku", "ah", "la") but hyphenated in the app ("-ku", "-ah", "-la"). | Hyphenate in the question bank too: "Patient-ku", "pregnant-ah", "kaal-la". Native review. |
| F22 | L | `questions.yaml` Q_PREGNANCY, tanglish prompt | "Patient pregnant ah irukkaanga?" | "irukkaanga" is a plural or honorific-plural form. The other honorific prompts use singular "solraaru" / "solraara" and the Tamil prompt uses singular honorific "இருக்கிறாரா". | Native review. Suggest "Patient pregnant-ah irukkaara?" to match the singular honorific. |
| F23 | M | `v2.ts` ta `details.location` (see F03), ta `voice.share` | "இருப்பிடத்தைப் பகிர்" | "இருப்பிடம்" (GPS position) and "இடம்" (incident place) are both used for location. Acceptable if the distinction is intentional, but it is not documented. | Keep "இருப்பிடம்" for GPS position and "சம்பவ இடம்" for incident place. Add a note in the glossary (native to confirm). |
| F24 | M | `web/helper/src/nav/strings.ts` ta `min`; `config/i18n/ta.json` `result.minutes` | "நிமி" vs "{n} நிமிடம்" | Unit abbreviation "நிமி" looks truncated, and the two Tamil files disagree (full word vs short form). | Use one form. Suggest "நிமி." or "நிமிடம்" in both. Native to choose. |
| F25 | L | `web/helper/src/nav/strings.ts` ta `straightLine`, `mockChip`, `lowAccuracy`, `accuracy` | "நேர்கோடு"; "MOCK ROUTE · நேர்கோடு, சாலை வழி அல்ல"; "GPS துல்லியம் குறைவு (±{m} மீ)" | Units are consistent ("மீ", "வி", "கி.மீ"). "GPS" kept in English everywhere, which is a reasonable loanword. No numeral or unit mismatch found in v2.ts. | No change. Recorded for completeness. |
| F26 | L | `v2.ts` ta `way2.ems`, `way2.adviceTitle` | "EMS 108 கட்டுப்பாட்டு அறை"; "EMS ஆலோசனை" | "EMS" kept in English next to Tamil. Consistent across the file. | No change. Recorded so the rule "EMS stays English" is written down. |
| F27 | L | Numerals across `v2.ts` (ta and tg) and `questions.yaml` | "108", "112", "Level {n}", "நிலை {n}", "Revision 1", "திருத்தம் 1" | All numerals are Arabic digits in both languages. No Tamil numerals are used anywhere. Consistent. | No change. Recorded so the numeral rule is written down. |

## Checked and consistent (no finding)

- "Ambulance" is "ஆம்புலன்ஸ்" in every ta key. Tanglish keeps "Ambulance".
- "Hospital" is "மருத்துவமனை" (and "மருத்துவமனைகள்" for plurals) in ta. "Level" is "நிலை" in ta.
- "Unknown / Don't know" is "தெரியவில்லை" (ta) and "Theriyala" (tg, yaml). Same word on every screen, including `ho.clinicianNote`.
- Yes/No in questions.yaml: "ஆம்" / "இல்லை" and "Aama" / "Illa" everywhere.
- "Back" is "பின்" in ta. "Destination" is "இலக்கு" in ta and "Destination" in tg.
- Key counts: en, ta and tg each have 210 keys, so no key is missing from either translation.

## Not in scope

- Native-speaker review of every Tamil and Tanglish string, including the suggestions above.
- Clinical review of question wording, the answer options, and the safety notices.
- The `config/i18n` legacy keys (M1) and the other `nav/strings.ts` keys, except units.
- Voice-provider output and any spoken Tamil or Tanglish audio.
