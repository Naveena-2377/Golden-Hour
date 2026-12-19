# Golden Hour 2.0 — Motion system

Status: design artifact for the prototype. Owner: UI motion. Source rules: `DESIGN_SPEC.md` section 5 (motion), section 3 (nav), section 4 (screens), section 6 (safety labelling), section 8 (live tracking and voice), section 9 (accessibility). Where this file adds a value the spec does not state, it is marked **added**. Where it departs from a spec range, it is marked **conflict**.

Principle: motion in this app exists to confirm an action and to show that the microphone is really listening. It never decorates an emergency. The Call 108 action, the urgency colour and the destination must be readable and tappable at the first frame.

## 1. Curves and durations (the whole vocabulary)

| Token | Value | Duration | Used for | Spec ref |
|---|---|---|---|---|
| `--gh-ease-enter` | `cubic-bezier(.2, .8, .2, 1)` | 360 ms | Sheet release settle, dialog rise, move | 5 (enter/move, 320–420 ms) |
| `--gh-ease-spring` | `cubic-bezier(.34, 1.02, .64, 1)` | 400 ms | Nav capsule only (about 2% overshoot) | 3, 5 |
| `--gh-ease-exit` | `cubic-bezier(.3, 0, .8, .15)` | 180 ms | Dismissals (dialog close, scrim) | added |
| `--gh-ease-fade` | `cubic-bezier(.4, 0, .2, 1)` | 200 ms (range 180–220) | Opacity fades, screen transitions | 5 (fades, 180–220 ms) |
| `--gh-ease-press` | `linear` on scale back to 1 with `ease-out` 120 ms | 120 ms | Press feedback | added |

Rules:
- Never use the browser default `ease`, `ease-in-out` or `linear` for anything except the press release and the halo opacity envelope.
- Only `transform` and `opacity` animate. The nav capsule moves by `transform`. The waveform bars scale with `transform: scaleY()`, never `height`.
- No looping animation runs when the microphone is off, the device is offline, or there is no emergency state to show (spec 5: "no fake looping animation when the mic is off").

## 2. What moves on each screen transition

Screen transition (any change of `data-screen`, including Home to Details to Voice to Recommended care):
- The incoming screen fades from opacity 0 to 1 and translates from `translateY(12px)` to 0. Duration 220 ms, `--gh-ease-fade`. **conflict:** spec 5 gives enter/move a range of 320–420 ms; the brief for this build sets 220 ms so that step-to-step taps do not feel slow during an emergency. Decision: 220 ms for screen transitions, because a screen change is an opacity-led step, not a large move. Spec owner to confirm.
- The outgoing screen is not animated. It is removed at once. Holding the old screen on screen delays the next action.
- The emergency bar (Call 108, DEMO chip, language) is fixed. It never animates on a screen change (spec 6: always visible).
- The bottom nav does not re-enter on a tab change. Only its capsule moves (section 3).

Within a screen:
- Answer buttons (yes/no, Q1 options) do not animate their position when chosen. The selected state changes colour and the check appears with opacity 0 to 1 over 180 ms.
- Radio rows (contact status) change border and check with the fade curve. No slide.
- Cards do not enter with stagger. A screen shows its content at once; stagger adds delay and hides the first useful line.

## 3. Navigation capsule (spec 3, spec 5)

- The white capsule slides between the four items with `transform: translateX()` over **400 ms** with `--gh-ease-spring` (about 2% overshoot, spec 5).
- The capsule width is `1.6×` the item width (spec 3). Width is set once per layout, not animated.
- Inactive icons go from 60% to full white or ink through opacity over 200 ms (fade curve). The icon colour is never animated through `color` on the capsule itself.
- Under reduced motion the capsule does not slide. It jumps to the new item and fades in from opacity 0.5 over 200 ms (opacity-only, section 8).
- The capsule must not be the only indication of the active tab. `aria-current="page"` carries the state for assistive tech.

## 4. Voice: microphone halos and waveform (spec 3 of screens, spec 5, spec 8)

Halos (the concentric rings behind the red mic):
- Two rings, scale 1.0 to 1.12 and opacity 0.9 to 0, period **1.6 s**, ease-in-out (the opacity envelope may use the fade curve). The second ring starts at 0.4 s offset so the pulse reads as a ripple.
- Halos run **only while listening**, that is while the mic is on and the stream is live. Mic off, permission denied, mock voice and the processing state show **no** halo animation. A static halo ring at 8% red is kept so the composition holds (spec 4.3: "concentric soft halos").
- The halo class toggles on `data-listening="true"` on the mic stage. Removing the attribute removes the animation at once. There is no fade-out of the pulse, so the stop is immediate.

Waveform bars (left and right of the mic):
- Bar height = scale factor from the smoothed RMS level (`useMicLevel`). Smoothing: attack 60 ms, release 240 ms (spec 5, spec 8).
- Bars are transformed with `scaleY` and updated once per animation frame by the level hook. No CSS keyframes drive the bars.
- Mic off or denied: bars are flat (`scaleY` at the minimum) and the caption says so in words. No idle wobble.
- The CSS transition on bar `transform` is `none`. The smoothing is done in the level hook, so a second CSS transition would double the lag.

Caption and transcript:
- The caption ("Listening…" when live, the not-connected or denied message otherwise) changes with a 180 ms fade. Text does not slide.
- The "Live" pill and the MOCK VOICE pill do not pulse. A pulsing live badge is decorative and competes with the caption.

## 5. Mic and press feedback (spec 9 for touch targets)

- Press feedback on every button: `transform: scale(0.97)` while pressed, returning to 1 over 120 ms (`--gh-ease-press`). The scale-down starts on pointer down, instantly; it is 120 ms only on release.
- Press feedback does not delay the click. The action fires on the click event, not after the animation ends.
- The mic button changes state (listening, off, disabled) with the colour and the icon. It does not bounce.
- Focus rings are not animated (spec 9: visible focus).

## 6. Bottom sheet (spec 4.5, spec 5, spec 7 map chrome)

Two snap points (spec 4.5 names the sheet content; the snap points are **added** by this document):
- **Collapsed**: shows the ETA line ("12 min (5.8 km)" with the grey estimate label when the value is not road) and the handle. Height about 132 px above the bottom nav.
- **Expanded**: shows the three actions (Route, Hospital, Report) and the Call 108 pill. Height about 36% of the viewport (sized to the actions and the emergency pill, so no empty band shows).
- The top snap is the expanded point. Dragging above it is resisted (rubber band).

Physics:
- Pointer drag follows the finger 1:1 inside the snap range.
- Above the top snap, the displacement is scaled by a rubber-band factor of **0.35** (the further the drag, the less the sheet moves). Pure function in `nav/sheetSnap.ts`.
- On release, the sheet goes to the nearest snap point. A flick with velocity over **0.5 px/ms** in one direction goes to the next snap point in that direction, regardless of distance.
- Settling uses `--gh-ease-enter`, 360 ms, transform only (`translateY`). The sheet never animates its height.
- The map does not move while the sheet moves (no parallax; spec 5 disables parallax under reduced motion, and the map must stay still for the route to read).
- Reduced motion: the sheet snaps instantly to the target point (no settle).

## 7. Emergency state changes (what must NOT distract)

When the triage colour, the destination, the ETA source or the handover state changes:
- The change is an instant swap of text and colour. No pulse, no shake, no flash, no count-up of the minutes.
- A new recommendation does not animate in with motion. It appears with the screen-transition fade only if the whole screen changed.
- ETA numbers do not animate. Counting from 0 to 12 min suggests a measured value that does not exist.
- The Recommended badge does not pulse. It is a static label (spec 6: badge only when `candidates_found`).
- A warning (stale GPS, low accuracy, network lost) appears at once. It does not blink.

## 8. Reduced motion (spec 5, spec 9)

`@media (prefers-reduced-motion: reduce)`:
- Halos: no animation. The static ring is kept at 8% red. (Spec: "disables halos".)
- Waveform bars: still respond to the real level, because they are information, not decoration. Their CSS transition is `none` and the level hook is unchanged. This is a deliberate exception and is noted in the implementation test.
- Screen transitions: opacity only. No `translateY`. Duration 220 ms.
- Nav capsule: no slide. Opacity-only (section 3).
- Sheet: no settle animation. Snaps instantly.
- Press feedback: scale is kept at 0.97 (it confirms a touch and is not a slide). Duration 120 ms is kept. **added:** pressing must still show feedback.
- Dialogs (the Call 108 popup): opacity-only, no rise.
- Parallax: none in this build.

## 9. What must NOT animate

1. **The Call 108 action.** The button, the popup and the call simulation open at once on click. No wait for an animation, no scale-up that delays the tap. The popup's fade is 200 ms and runs after the state change. (spec 6 says Call 108 is never gated.)
2. **The emergency bar** (Call 108, DEMO chip, language). Fixed, static.
3. **The urgency colour and the destination.** Instant swap (section 7).
4. **Warnings and errors.** Instant.
5. **Any idle loop when no mic or no emergency state is live.** Spec 5: no fake looping animation.
6. **Data the user is reading.** Text does not slide, fade in per word, or type out. The transcript, the ETA and the evidence labels are shown at once.
7. **Maps.** No map pan or zoom animation on the first fix while the user is reading a hospital card. The camera moves only on Recenter (user action).
8. **Layout.** No `width`, `height`, `top`, `left` animation anywhere except the measured capsule placement (set, not animated).
9. **Anything that repeats while a user is driving or holding the phone** beyond the listening halo.

## 10. Test and review checklist

- Each animated element has a class in `web/helper/src/styles/tokens.css` or `base.css`. No inline `transition` for a looping effect.
- `prefers-reduced-motion: reduce` disables halo animation (test: `test/motion.test.tsx`).
- The mic is off in every build without a voice provider. Halos do not run then (`data-listening="false"`).
- Frame budget: transform and opacity only, so the work stays on the compositor. Check with the Performance panel on a mid-range Android device before a release.
- Screenshots at 390×844 show no motion artefacts. Motion is not visible in static screenshots, so the review uses the rules above, not the images.

## 11. Open decisions for the spec owner

- Screen transition duration: 220 ms here, spec range for enter is 320–420 ms (**conflict**, see section 2).
- Sheet snap heights and the rubber-band factor 0.35 are **added** values, not in the spec.
- Press feedback scale 0.97 for 120 ms is the brief value; the spec is silent.
