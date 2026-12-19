// Golden Hour 2.0 strings for the redesigned screens. ONE place for new keys.
// Legacy keys still come from config/i18n (M1). Lookup order: v2 for the language, v2 English, legacy, key.
// Tanglish ("tg") is romanised Tamil. Every Tamil and Tanglish string below is an UNREVIEWED DRAFT by the
// build team and must be checked by a Tamil speaker before any real use.
export type V2Lang = 'en' | 'ta' | 'tg';

const en = {
  'bar.demo': 'DEMO',
  'bar.call108': 'Call 108',
  'bar.call112': '112',
  'nav.home': 'Home',
  'nav.map': 'Hospitals',
  'nav.report': 'Report',
  'nav.profile': 'Profile',
  'nav.label': 'Main navigation',
  'lang.label': 'Language',
  'lang.en': 'English',
  'lang.ta': 'தமிழ்',
  'lang.tg': 'Tanglish',
  'sim.body108': 'This is a simulation. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised.',
  'sim.body112': 'This is a simulation. Calling 112 will connect to the real emergency service once Golden Hour is scalable and authorised.',
  'sim.bodyHospital': 'This is a simulation. Calling {name} will connect to the real hospital once Golden Hour is scalable and authorised.',
  'sim.understood': 'Understood',
  'sim.label': 'Simulation notice',
} as const;

type Keys = keyof typeof en;

const ta: Record<Keys, string> = {
  // DRAFT, UNREVIEWED
  'bar.demo': 'DEMO',
  'bar.call108': '108 அழை',
  'bar.call112': '112',
  'nav.home': 'முகப்பு',
  'nav.map': 'மருத்துவமனைகள்',
  'nav.report': 'அறிக்கை',
  'nav.profile': 'சுயவிவரம்',
  'nav.label': 'முதன்மை வழிசெலுத்தல்',
  'lang.label': 'மொழி',
  'lang.en': 'English',
  'lang.ta': 'தமிழ்',
  'lang.tg': 'Tanglish',
  'sim.body108': 'இது ஒரு உருவகப்படுத்தல். Golden Hour அளவிடக்கூடியதாகவும் அங்கீகரிக்கப்பட்டதாகவும் ஆன பிறகு 108 அழைப்பு உண்மையான அவசர சேவையுடன் இணைக்கப்படும்.',
  'sim.body112': 'இது ஒரு உருவகப்படுத்தல். Golden Hour அளவிடக்கூடியதாகவும் அங்கீகரிக்கப்பட்டதாகவும் ஆன பிறகு 112 அழைப்பு உண்மையான அவசர சேவையுடன் இணைக்கப்படும்.',
  'sim.bodyHospital': 'இது ஒரு உருவகப்படுத்தல். Golden Hour அளவிடக்கூடியதாகவும் அங்கீகரிக்கப்பட்டதாகவும் ஆன பிறகு {name} அழைப்பு உண்மையான மருத்துவமனையுடன் இணைக்கப்படும்.',
  'sim.understood': 'புரிந்தது',
  'sim.label': 'உருவகப்படுத்தல் அறிவிப்பு',
};

const tg: Record<Keys, string> = {
  // DRAFT, UNREVIEWED
  'bar.demo': 'DEMO',
  'bar.call108': '108 Call pannu',
  'bar.call112': '112',
  'nav.home': 'Home',
  'nav.map': 'Hospitals',
  'nav.report': 'Report',
  'nav.profile': 'Profile',
  'nav.label': 'Main navigation',
  'lang.label': 'Mozhi',
  'lang.en': 'English',
  'lang.ta': 'தமிழ்',
  'lang.tg': 'Tanglish',
  'sim.body108': 'Idhu oru simulation. Golden Hour scalable-um authorised-um aana piragu 108 call real emergency service-ah connect pannum.',
  'sim.body112': 'Idhu oru simulation. Golden Hour scalable-um authorised-um aana piragu 112 call real emergency service-ah connect pannum.',
  'sim.bodyHospital': 'Idhu oru simulation. Golden Hour scalable-um authorised-um aana piragu {name} call real hospital-ah connect pannum.',
  'sim.understood': 'Puriyudhu',
  'sim.label': 'Simulation notice',
};

export const V2: Record<V2Lang, Record<string, string>> = { en, ta, tg };
