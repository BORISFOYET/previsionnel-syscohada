// Reads the JSON content edited in Pages CMS and returns it in the shape used by build.mjs.
import { readFileSync, readdirSync } from 'node:fs';
import { join, dirname, basename } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ui } from './site.mjs';

const dir = dirname(fileURLToPath(import.meta.url));
const read = (f) => JSON.parse(readFileSync(join(dir, f), 'utf8'));
const folder = (d) => readdirSync(join(dir, d)).filter((f) => f.endsWith('.json')).map((f) => ({ slug: basename(f, '.json'), ...read(join(d, f)) }));

const s = read('settings.json');
export const config = {
  url: (s.url || '').replace(/\/$/, ''),
  email: s.email,
  phones: (s.phones || []).map((p) => ({ display: p.display, tel: p.display.replace(/[^+\d]/g, ''), label: p.label_en, labelFr: p.label_fr })),
  whatsapp: String(s.whatsapp || '').replace(/\D/g, ''),
  address: { en: s.address_en, fr: s.address_fr },
  socials: (s.socials || []).filter((x) => x.url),
  formEndpoint: s.web3forms_key ? 'https://api.web3forms.com/submit' : `https://formsubmit.co/ajax/${s.form_email || s.email}`,
  web3formsKey: s.web3forms_key || '',
  offices: (s.offices || []).filter((o) => o.city).map((o) => ({ ...o, tel: String(o.phone || '').replace(/[^+\d]/g, '') })),
  booking: s.booking_url || '',
  legal: s.legal || {},
  gsv: s.google_site_verification || '',
};
export const clients = read('clients.json').clients || [];
export const clientLogos = (read('clients.json').logos || []).filter((c) => c.logo);
export const products = read('products.json').products || [];
export const team = read('team.json').members || [];

const byOrder = (a, b) => (a.order ?? 99) - (b.order ?? 99) || a.slug.localeCompare(b.slug);
export const services = folder('services').sort(byOrder);
export const categories = (read('service-categories.json').categories || []).map((c) => ({ ...c, services: services.filter((x) => x.category === c.slug) })).filter((c) => c.services.length);
export const industries = folder('industries').sort(byOrder);
export const insights = folder('insights').filter((a) => !a.draft).sort((a, b) => String(b.date).localeCompare(String(a.date)));

const home = read('home.json');
export const homeImages = home.images || {};
const about = read('about.json');
export const t = {};
for (const lang of ['en', 'fr']) {
  const H = home[lang], A = about[lang];
  t[lang] = {
    ...ui[lang],
    hero: H.hero,
    stats: (H.stats || []).map((x) => [x.value, x.label]),
    homeServicesTitle: H.services_title, homeServicesText: H.services_text,
    homeIndustriesTitle: H.industries_title, homeIndustriesText: H.industries_text,
    homeInsightsTitle: H.insights_title, homeInsightsText: H.insights_text,
    homeProductsTitle: H.products_title, homeProductsText: H.products_text,
    clientsTitle: H.clients_title, clientsText: H.clients_text,
    ctaTitle: H.cta_title, ctaText: H.cta_text,
    steps: (H.steps || []).map((x) => [x.title, x.text]),
    methodTitle: H.method_title, methodText: H.method_text, band1: H.band1_text, band2: H.band2_text,
    about: { title: ui[lang].about.title, lead: A.lead, storyTitle: A.story_title, story: A.story || [], missionTitle: A.mission_title, mission: A.mission,
      missionsTitle: A.missions_title, missions: (A.missions || []).map((x) => [x.title, x.text]),
      valuesTitle: A.values_title, values: (A.values || []).map((x) => [x.title, x.text]), teamTitle: A.team_title, teamText: A.team_text },
  };
}
