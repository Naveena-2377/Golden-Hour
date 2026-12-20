// Navigation UI strings, English and Tamil. Kept local to src/nav so the shared config/i18n files are untouched.
// The Tamil copy is a draft and has not been reviewed by a Tamil speaker.
export type NavLang = 'en' | 'ta';

const STRINGS = {
  en: {
    route: 'Route',
    hospital: 'Hospital',
    report: 'Report',
    to: 'To {name}',
    etaUnavailable: 'ETA unavailable',
    sheetExpand: 'Show route actions',
    sheetCollapse: 'Hide route actions',
    min: 'min',
    km: 'km',
    straightLine: 'straight line',
    staleBanner: 'Location is old — check GPS',
    offlineBanner: 'No network: showing last route',
    routeUnavailable: 'Route unavailable',
    roadUnavailableBanner: 'Route unavailable: no road route, so no ETA. Straight-line distance only.',
    rerouting: 'Recalculating route…',
    deniedBanner: 'Location permission is off. Turn it on in settings.',
    lowAccuracy: 'GPS accuracy is low (±{m} m)',
    accuracy: 'Accuracy ±{m} m',
    lastFix: 'last fix {s} s ago',
    noFix: 'Waiting for GPS…',
    recenter: 'Recenter map',
    incident: 'Incident',
  },
  ta: {
    route: 'வழி',
    hospital: 'மருத்துவமனை',
    report: 'அறிக்கை',
    to: '{name} நோக்கி',
    etaUnavailable: 'வரும் நேரம் கிடைக்கவில்லை',
    sheetExpand: 'வழி செயல்களைக் காட்டு (வரைவு)',
    sheetCollapse: 'வழி செயல்களை மறை (வரைவு)',
    min: 'நிமி',
    km: 'கி.மீ',
    straightLine: 'நேர்கோடு',
    staleBanner: 'இருப்பிடம் பழையது — GPS ஐ சரிபார்க்கவும்',
    offlineBanner: 'இணையம் இல்லை: கடைசி வழியைக் காட்டுகிறது',
    routeUnavailable: 'வழி கிடைக்கவில்லை',
    roadUnavailableBanner: 'வழி கிடைக்கவில்லை: சாலை வழி இல்லை, எனவே வரும் நேரம் இல்லை. நேர்கோட்டு தூரம் மட்டும்.',
    rerouting: 'வழி மீண்டும் கணக்கிடப்படுகிறது…',
    deniedBanner: 'இருப்பிட அனுமதி இல்லை. அமைப்புகளில் இயக்கவும்.',
    lowAccuracy: 'GPS துல்லியம் குறைவு (±{m} மீ)',
    accuracy: 'துல்லியம் ±{m} மீ',
    lastFix: '{s} வி முன்பு',
    noFix: 'GPS க்காகக் காத்திருக்கிறது…',
    recenter: 'வரைபடத்தை மையப்படுத்து',
    incident: 'சம்பவ இடம்',
  },
} as const;

export type NavStringKey = keyof typeof STRINGS.en;

export function navT(lang: NavLang, key: NavStringKey, vars?: Record<string, string | number>): string {
  let s: string = STRINGS[lang][key] || STRINGS.en[key];
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  return s;
}
