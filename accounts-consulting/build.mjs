// Static site generator for ACCOUNT'S CONSULTING. No dependencies: `node build.mjs` writes the site to dist/.
import { mkdirSync, writeFileSync, rmSync, cpSync, readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { config, clients, clientLogos, products, team, t, services, categories, industries, insights, homeImages } from './content/load.mjs';
import { legalPages, LEGAL_UPDATED } from './content/legal.mjs';

const root = dirname(fileURLToPath(import.meta.url));
// Cache busting: append a short content hash so browsers never keep an old file after an update.
const ver = (url) => {
  const f = join(root, url.replace(/^\//, ''));
  if (!url.startsWith('/assets/') || !existsSync(f)) return url;
  return `${url}?v=${createHash('md5').update(readFileSync(f)).digest('hex').slice(0, 8)}`;
};
// Photos: an image chosen in Pages CMS wins, then a file in assets/img/site/<name>.jpg, then a provisional sector photo.
const pic = (chosen, name, fallback) => {
  if (chosen) return ver(chosen);
  if (existsSync(join(root, 'assets/img/site', `${name}.jpg`))) return ver(`/assets/img/site/${name}.jpg`);
  return ver(`/assets/img/industries/${fallback}.jpg`);
};
const PROVISIONAL = {
  hero: 'professional-services', band1: 'agriculture-agribusiness', band2: 'import-export-trade',
  method: ['real-estate', 'professional-services', 'construction-public-works', 'retail-distribution'],
  'business-plan-financial-forecast': 'financial-services', 'business-creation': 'technology-digital', 'training': 'education-training', 'financial-advisory': 'financial-services', 'internal-external-audit': 'manufacturing-industry', 'monthly-reporting': 'retail-distribution', 'finance-function-setup': 'professional-services', 'tax-compliance-tax-audit': 'import-export-trade', 'corporate-secretarial': 'professional-services', 'management-control-dashboards': 'retail-distribution', 'internal-control-procedures': 'manufacturing-industry', 'payroll-social': 'hospitality-tourism', 'feasibility-studies': 'agriculture-agribusiness', 'market-research': 'retail-distribution', 'fundraising-support': 'diaspora-investors', 'investor-pitch-memorandum': 'professional-services', 'business-valuation': 'financial-services', 'growth-strategy': 'transport-logistics', 'restructuring-turnaround': 'construction-public-works', 'outsourced-cfo': 'professional-services', 'budgeting-forecasting': 'retail-distribution', 'cash-flow-management': 'financial-services', 'cost-optimisation': 'manufacturing-industry', 'financial-modelling': 'technology-digital', 'risk-management': 'energy-utilities', 'procedures-manuals': 'professional-services', 'corporate-governance': 'real-estate', 'regulatory-compliance': 'healthcare-pharmacy', 'finance-digitalisation': 'technology-digital', 'dashboards-business-intelligence': 'telecom-media', 'financial-modelling-tools': 'education-training', 'budgeting-forecasting-tools': 'retail-distribution', 'cash-flow-forecasting-tools': 'financial-services', 'automated-reporting': 'telecom-media', 'internal-control-risk-tools': 'manufacturing-industry', 'erp-selection-implementation': 'automotive-equipment', 'process-automation': 'technology-digital', 'data-analytics': 'telecom-media',
  'what-a-banker-looks-for-in-your-business-plan': 'financial-services', 'four-ways-to-finance-your-project': 'diaspora-investors',
  'choosing-your-legal-form-under-ohada': 'crafts-creative', 'syscohada-essentials-for-business-owners': 'manufacturing-industry',
};
const featuredServices = services.filter((s) => s.featured);
const svcImg = (s) => pic(s.image, `service-${s.slug}`, PROVISIONAL[s.slug] || 'professional-services');
const CAT_FALLBACK = { 'strategy-growth': ['category-strategy-growth', 'financial-services'], 'finance-performance': ['category-finance-performance', 'financial-services'], 'governance-risk-compliance': ['category-governance-risk-compliance', 'manufacturing-industry'], 'digital-finance': ['category-digital-finance', 'technology-digital'], training: ['category-training', 'education-training'] };
const catImg = (c) => pic(c.image, ...(CAT_FALLBACK[c.slug] || [`category-${c.slug}`, 'professional-services']));
const catOf = (s) => categories.find((c) => c.slug === s.category);
const insImg = (a) => pic(a.image, `insight-${a.slug}`, PROVISIONAL[a.slug] || 'professional-services');
const indImg = (i) => ver(i.image || `/assets/img/industries/${i.slug}.jpg`);
const out = join(root, 'dist');
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
cpSync(join(root, 'assets'), join(out, 'assets'), { recursive: true });

const LANGS = ['en', 'fr'];
const pages = [];
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const prefix = (lang) => (lang === 'en' ? '' : '/fr');
const href = (lang, path) => `${prefix(lang)}${path}`;
const fmtDate = (d, lang) => new Date(d + 'T12:00:00Z').toLocaleDateString(lang === 'en' ? 'en-GB' : 'fr-FR', { day: 'numeric', month: 'long', year: 'numeric' });
const year = new Date().getFullYear();
const topicOf = (a) => services.find((s) => s.slug === a.topic) || services[0];

const icons = {
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  ledger: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  building: '<path d="M4 21V7l8-4 8 4v14M9 21v-5h6v5M8 10h.01M12 10h.01M16 10h.01M8 13.5h.01M16 13.5h.01M2 21h20"/>',
  cap: '<path d="M2 9l10-5 10 5-10 5L2 9z"/><path d="M6 11v5c2 2 10 2 12 0v-5M22 9v6"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  chevron: '<path d="M6 9l6 6 6-6"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M3 7l9 6 9-6"/>',
  phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a1 1 0 0 1-1 1A16 16 0 0 1 4 5a1 1 0 0 1 1-1"/>',
  pin: '<path d="M12 21s-7-6.5-7-12a7 7 0 0 1 14 0c0 5.5-7 12-7 12z"/><circle cx="12" cy="9" r="2.5"/>',
};
const icon = (name, cls = 'ic') => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
const arrow = icon('arrow', 'ic ic-arrow');

const socialIcons = {
  LinkedIn: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7.5 10v6.5M7.5 7.5v.01M11 16.5V10M11 13c0-2 1.2-3 2.7-3s2.3 1 2.3 3v3.5"/>',
  Facebook: '<path d="M14 8h3V4h-3a4 4 0 0 0-4 4v2H7v4h3v8h4v-8h3l1-4h-4V8z"/>',
  Instagram: '<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17.5 6.5h.01"/>',
  TikTok: '<path d="M14 3v11.5a3.5 3.5 0 1 1-3.5-3.5M14 3c.5 3 2.5 5 6 5"/>',
  YouTube: '<rect x="2" y="5" width="20" height="14" rx="4"/><path d="M10 9l5 3-5 3V9z"/>',
};
// Booking: the booking link from Pages CMS if set, otherwise a WhatsApp chat with a ready-made message.
const bookUrl = (lang) => config.booking || `https://wa.me/${config.whatsapp}?text=${encodeURIComponent(t[lang].contact.bookMsg)}`;
const officeName = (o, lang) => `${o.city}, ${lang === 'fr' ? o.country_fr : o.country_en}`;
const officeList = (lang, withNote = true) => config.offices.map((o) => {
  const a = lang === 'fr' ? o.address_fr : o.address_en, note = lang === 'fr' ? o.note_fr : o.note_en;
  return `<li class="office">${icon('pin')}<div><strong>${esc(officeName(o, lang))}</strong>${withNote && note ? ` <small>${esc(note)}</small>` : ''}<span>${a ? esc(a) : t[lang].contact.addressSoon}</span>${o.phone ? `<a href="tel:${o.tel}">${esc(o.phone)}</a>` : ''}</div></li>`;
}).join('');
const social = (s) => `<a href="${s.url}" target="_blank" rel="noopener" aria-label="${s.name}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${socialIcons[s.name]}</svg></a>`;

// ---------- layout ----------
function header(lang, path) {
  const L = t[lang];
  const other = lang === 'en' ? 'fr' : 'en';
  const svcLinks = categories.map((c) => `<li class="m-cat">${esc(c[lang].title)}</li>${c.services.map((s) => `<li><a href="${href(lang, `/services/${s.slug}/`)}">${esc(s[lang].title)}</a></li>`).join('')}`).join('');
  const megaCats = categories.map((c) => `<div class="mega-cat"><a class="mega-cat-t" href="${href(lang, `/services/#${c.slug}`)}">${esc(c[lang].title)}</a><ul>${c.services.map((s) => `<li><a href="${href(lang, `/services/${s.slug}/`)}">${esc(s[lang].title)}</a></li>`).join('')}</ul></div>`).join('');
  const indLinks = industries.map((i) => `<li><a href="${href(lang, `/industries/${i.slug}/`)}">${esc(i[lang].title)}</a></li>`).join('');
  const feat = insights[0];
  const isActive = (p) => (path.startsWith(p) ? ' aria-current="page"' : '');
  return `
<a class="skip" href="#main">${L.skip}</a>
<header class="site-header">
  <div class="wrap bar">
    <a class="brand" href="${href(lang, '/')}" aria-label="ACCOUNT'S CONSULTING">
      <img src="/assets/img/logo.png" alt="Account's" width="156" height="32"><span class="brand-sub">CONSULTING</span>
    </a>
    <nav class="main-nav" aria-label="Main">
      <ul>
        <li class="has-mega"><button class="nav-btn" aria-expanded="false" aria-controls="mega-services"${isActive('/services')}>${L.nav.services}${icon('chevron', 'ic chev')}</button>
          <div class="mega mega-svc" id="mega-services"><div class="wrap mega-in">
            <div class="mega-main wide">
              <a class="mega-title" href="${href(lang, '/services/')}">${L.nav.services} ${arrow}</a>
              <p class="mega-lead">${L.servicesLead}</p>
              <div class="mega-cats">${megaCats}</div>
            </div>
          </div></div>
        </li>
        <li class="has-mega"><button class="nav-btn" aria-expanded="false" aria-controls="mega-industries"${isActive('/industries')}>${L.nav.industries}${icon('chevron', 'ic chev')}</button>
          <div class="mega" id="mega-industries"><div class="wrap mega-in">
            <div class="mega-main wide">
              <a class="mega-title" href="${href(lang, '/industries/')}">${L.nav.industries} ${arrow}</a>
              <p class="mega-lead">${L.industriesLead}</p>
              <ul class="mega-list cols-4">${indLinks}</ul>
            </div>
          </div></div>
        </li>
        <li><a class="nav-link" href="${href(lang, '/insights/')}"${isActive('/insights')}>${L.nav.insights}</a></li>
        <li><a class="nav-link" href="${href(lang, '/digital-products/')}"${isActive('/digital-products')}>${L.nav.products}</a></li>
        <li><a class="nav-link" href="${href(lang, '/about/')}"${isActive('/about')}>${L.nav.about}</a></li>
      </ul>
    </nav>
    <div class="bar-right">
      <a class="lang" href="${href(other, path)}" hreflang="${other}" lang="${other}" title="${t[other].otherLang === 'English' ? 'Français' : 'English'}"><span${lang === 'en' ? ' class="on"' : ''}>EN</span><span class="sep">|</span><span${lang === 'fr' ? ' class="on"' : ''}>FR</span></a>
      <a class="btn btn-primary btn-sm hide-m" href="${href(lang, '/contact/')}">${L.nav.contact}</a>
      <button class="burger" aria-expanded="false" aria-controls="mobile-nav" aria-label="${L.menu}"><span></span><span></span><span></span></button>
    </div>
  </div>
  <div class="mobile-nav" id="mobile-nav" hidden>
    <div class="wrap">
      <details><summary>${L.nav.services}${icon('chevron', 'ic chev')}</summary><ul><li><a href="${href(lang, '/services/')}">${L.allServices}</a></li>${svcLinks}</ul></details>
      <details><summary>${L.nav.industries}${icon('chevron', 'ic chev')}</summary><ul><li><a href="${href(lang, '/industries/')}">${L.allIndustries}</a></li>${indLinks}</ul></details>
      <a class="m-link" href="${href(lang, '/insights/')}">${L.nav.insights}</a>
      <a class="m-link" href="${href(lang, '/digital-products/')}">${L.nav.products}</a>
      <a class="m-link" href="${href(lang, '/about/')}">${L.nav.about}</a>
      <a class="btn btn-primary btn-block" href="${href(lang, '/contact/')}">${L.nav.contact}</a>
    </div>
  </div>
</header>`;
}

function footer(lang) {
  const L = t[lang];
  return `
<footer class="site-footer">
  <div class="wrap foot-grid">
    <div class="foot-brand">
      <img src="/assets/img/logo-white.png" alt="Account's" width="156" height="32"><span class="brand-sub light">CONSULTING</span>
      <p>${L.tagline}</p>
      <div class="socials">${config.socials.map(social).join('')}</div>
    </div>
    <div><h3>${L.nav.services}</h3><ul>${categories.map((c) => `<li><a href="${href(lang, `/services/#${c.slug}`)}">${esc(c[lang].title)}</a></li>`).join('')}</ul></div>
    <div><h3>${L.footer.company}</h3><ul>
      <li><a href="${href(lang, '/about/')}">${L.nav.about}</a></li>
      <li><a href="${href(lang, '/industries/')}">${L.nav.industries}</a></li>
      <li><a href="${href(lang, '/insights/')}">${L.nav.insights}</a></li>
      <li><a href="${href(lang, '/digital-products/')}">${L.nav.products}</a></li>
      <li><a href="${href(lang, '/contact/')}">${L.nav.contact}</a></li></ul></div>
    <div><h3>${L.contact.direct}</h3><ul class="contact-list">
      <li>${icon('mail')}<a href="mailto:${config.email}">${config.email}</a></li>
      <li>${icon('phone')}<a href="https://wa.me/${config.whatsapp}" target="_blank" rel="noopener">${L.contact.whatsapp}</a></li></ul>
      <h3 class="foot-h3b">${L.footer.offices}</h3><ul class="contact-list offices">${officeList(lang, false)}</ul></div>
  </div>
  <div class="wrap foot-bottom"><span>© ${year} ACCOUNT'S CONSULTING. ${L.footer.rights}</span>
    <nav class="foot-legal" aria-label="Legal"><a href="${href(lang, '/legal-notice/')}">${L.footer.legal}</a><a href="${href(lang, '/privacy/')}">${L.footer.privacy}</a><a href="${href(lang, '/cookies/')}">${L.footer.cookies}</a><a href="${href(lang === 'en' ? 'fr' : 'en', '/')}">${L.otherLang}</a></nav></div>
</footer>`;
}

function page({ lang, path, title, description, body, type = 'website', jsonld, image }) {
  const L = t[lang];
  const brand = "ACCOUNT'S CONSULTING";
  let fullTitle = title ? `${title} | ${brand}` : `${brand} | ${L.seoTitle || L.tagline}`;
  if (title && fullTitle.length > 65) fullTitle = title.length > 60 ? title : `${title} | ACCOUNT'S`;
  let desc = description || L.description;
  if (desc.length < 110 && L.seoSuffix && desc.length + L.seoSuffix.length + 1 <= 160) desc = `${desc} ${L.seoSuffix}`;
  const url = config.url + href(lang, path);
  const ogImg = config.url + (image ? image.split('?')[0] : '/assets/img/og.jpg');
  // Breadcrumb structured data, built from the path
  const segs = path.split('/').filter(Boolean);
  const secName = { services: L.nav.services, industries: L.nav.industries, insights: L.nav.insights };
  const bcItems = [[brand, '/']];
  if (segs.length) {
    if (segs.length > 1 && secName[segs[0]]) bcItems.push([secName[segs[0]], `/${segs[0]}/`]);
    bcItems.push([title || brand, path]);
  }
  const lds = [].concat(jsonld || []);
  if (segs.length) lds.push({ '@context': 'https://schema.org', '@type': 'BreadcrumbList', itemListElement: bcItems.map(([n, p], i) => ({ '@type': 'ListItem', position: i + 1, name: n, item: config.url + href(lang, p) })) });
  const html = `<!DOCTYPE html>
<html lang="${lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(fullTitle)}</title>
<meta name="description" content="${esc(desc)}">
<link rel="canonical" href="${url}">
<link rel="alternate" hreflang="en" href="${config.url}${href('en', path)}">
<link rel="alternate" hreflang="fr" href="${config.url}${href('fr', path)}">
<link rel="alternate" hreflang="x-default" href="${config.url}${href('en', path)}">
<meta property="og:type" content="${type}">
<meta property="og:site_name" content="ACCOUNT'S CONSULTING">
<meta property="og:title" content="${esc(fullTitle)}">
<meta property="og:description" content="${esc(desc)}">
<meta property="og:url" content="${url}">
<meta property="og:image" content="${ogImg}">
<meta property="og:locale" content="${L.locale}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="${ogImg}">
<meta name="theme-color" content="#331C77">
<script src="${ver('/assets/boot.js')}"></script>
<link rel="icon" type="image/png" href="/assets/img/favicon.png">
<link rel="apple-touch-icon" href="/assets/img/apple-touch-icon.png">
<link rel="preload" href="/assets/fonts/inter-latin-1.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/sourceserif4-latin-3.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="${ver('/assets/fonts/fonts.css')}">${config.gsv ? `\n<meta name="google-site-verification" content="${esc(config.gsv)}">` : ''}
<link rel="stylesheet" href="${ver('/assets/style.css')}">
${lds.map((j) => `<script type="application/ld+json">${JSON.stringify(j).replace(/</g, '\\u003c')}</script>`).join('\n')}
</head>
<body>
${header(lang, path)}
<main id="main">
${body}
</main>
${footer(lang)}
<script src="${ver('/assets/main.js')}" defer></script>
<script src="${ver('/assets/motion.js')}" defer></script>
${body.includes('data-squeeze') ? `<script src="${ver('/assets/squeeze.js')}" defer></script>` : ''}
${body.includes('data-taxi') ? `<script src="${ver('/assets/taxi.js')}" defer></script>` : ''}
${body.includes('data-tilted') ? `<script src="${ver('/assets/tilted.js')}" defer></script>` : ''}
<script defer src="/_vercel/insights/script.js"></script>
</body>
</html>`;
  const file = join(out, prefix(lang), path, path.endsWith('/') ? 'index.html' : '');
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, html);
  if (path.endsWith('/')) pages.push(href(lang, path));
}

// ---------- shared blocks ----------
const ctaBand = (lang) => `
<section class="cta-band"><div class="wrap cta-in">
  <div><h2>${t[lang].ctaTitle}</h2><p>${t[lang].ctaText}</p></div>
  <div class="cta-btns"><a class="btn btn-light" href="${href(lang, '/contact/')}">${t[lang].nav.contact} ${arrow}</a>
  <a class="btn btn-ghost" href="${bookUrl(lang)}" target="_blank" rel="noopener">${t[lang].contact.book}</a></div>
</div></section>`;

const pageHead = (eyebrow, title, lead, crumbs = '') => `
<section class="page-head"><div class="wrap">
  ${crumbs}
  ${eyebrow ? `<p class="eyebrow">${eyebrow}</p>` : ''}
  <h1>${title}</h1>
  ${lead ? `<p class="lead">${lead}</p>` : ''}
</div></section>`;

const crumbs = (lang, items) => `<nav class="crumbs" aria-label="Breadcrumb">${items.map(([label, p], i) => (p && i < items.length - 1 ? `<a href="${href(lang, p)}">${esc(label)}</a>` : `<span>${esc(label)}</span>`)).join('<span class="sl">/</span>')}</nav>`;

const serviceCard = (lang, s, withImg = false) => `
<a class="card svc-card${withImg ? ' has-img' : ''}" href="${href(lang, `/services/${s.slug}/`)}">
  ${withImg ? `<div class="card-img"><img src="${svcImg(s)}" alt="" loading="lazy"></div>` : ''}
  <span class="svc-icon">${icon(s.icon)}</span>
  <h3>${esc(s[lang].title)}</h3>
  <p>${esc(s[lang].summary)}</p>
  <span class="more">${t[lang].learnMore} ${arrow}</span>
</a>`;

const catCard = (lang, c) => `
<a class="card svc-card has-img" href="${href(lang, `/services/#${c.slug}`)}">
  <div class="card-img"><img src="${catImg(c)}" alt="" loading="lazy"></div>
  <h3>${esc(c[lang].title)}</h3>
  <p>${esc(c[lang].summary)}</p>
  <span class="more">${t[lang].learnMore} ${arrow}</span>
</a>`;

const insightCard = (lang, a, big = false) => `
<a class="card ins-card${big ? ' big' : ''}" href="${href(lang, `/insights/${a.slug}/`)}">
  <div class="ins-art card-img" aria-hidden="true"><img src="${insImg(a)}" alt="" loading="lazy"></div>
  <div class="ins-body">
    <p class="meta">${esc(topicOf(a)[lang].short)} · ${a.minutes} ${t[lang].minRead}</p>
    <h3>${esc(a[lang].title)}</h3>
    <p>${esc(a[lang].excerpt)}</p>
    <span class="more">${t[lang].readMore} ${arrow}</span>
  </div>
</a>`;

const industryWall = (lang) => {
  const imgs = industries.map((i) => ({ src: ver(i.image || `/assets/img/industries/${i.slug}.jpg`), label: i[lang].title }));
  return `<div class="tg-wrap" data-tilted data-tile="44" data-speed="3.5" data-images="${esc(JSON.stringify(imgs))}"></div>`;
};

const photoBand = (src, text) => `
<section class="photo-band"><div class="pb-img" data-parallax="0.18"><img src="${src}" alt="" loading="lazy"></div>
  <div class="wrap pb-in"><p class="pb-quote" data-rv>${esc(text)}</p></div></section>`;

const pageVisual = (src, alt = '', focus = '') => `
<div class="page-visual"><div class="pv-img${focus ? ' pv-still' : ''}"${focus ? '' : ' data-parallax="0.12"'}><img src="${src}" alt="${esc(alt)}"${focus ? ` style="object-position:${esc(focus)}"` : ''}></div></div>`;

// Logo sizing: same visual area for every client logo, whatever its shape (PNG size read from the file header).
const logoStyle = (url, area = 12000) => {
  try {
    const b = readFileSync(join(root, url.replace(/^\//, '')));
    const w = b.readUInt32BE(16), h = b.readUInt32BE(20), r = w / h;
    return ` style="width:${Math.round(Math.sqrt(area * r))}px;height:${Math.round(Math.sqrt(area / r))}px"`;
  } catch { return ''; }
};
const clientsMarquee = (lang) => {
  if (clientLogos.length) {
    const logos = clientLogos.map((c) => `<li class="logo"><img src="${ver(c.logo)}" alt="${esc(c.name)}"${logoStyle(c.logo)} loading="lazy"></li>`).join('');
    const set = logos.repeat(Math.max(1, Math.ceil(10 / clientLogos.length)));
    return `
<section class="section clients"><div class="wrap">
  <div class="sec-head"><h2>${t[lang].clientsTitle}</h2><p>${t[lang].clientsText}</p></div></div>
  <div class="marquee logos" aria-label="${esc(t[lang].clientsTitle)}"><div class="mq-track"><ul>${set}</ul><ul aria-hidden="true">${set}</ul></div></div>
</section>`;
  }
  const row = clients.map((c) => `<li>${esc(c)}</li>`).join('<li class="dot" aria-hidden="true"></li>');
  return `
<section class="section clients"><div class="wrap">
  <div class="sec-head"><h2>${t[lang].clientsTitle}</h2><p>${t[lang].clientsText}</p></div></div>
  <div class="marquee" aria-label="${esc(t[lang].clientsTitle)}"><div class="mq-track"><ul>${row}<li class="dot" aria-hidden="true"></li></ul><ul aria-hidden="true">${row}<li class="dot" aria-hidden="true"></li></ul></div></div>
</section>`;
};

const squeezeBlock = (lang) => {
  const L = t[lang];
  return `<div class="sq" data-squeeze>
    <div class="sq-ctrl"><button type="button" class="sq-arrow sq-prev" aria-label="${lang === 'fr' ? 'Précédent' : 'Previous'}"><svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M9.6 2.6 5.1 7.1h9.1v1.8H5.1l4.5 4.5-1.2 1.2-6-6L1.8 8l.6-.6 6-6 1.2 1.2Z"/></svg></button><button type="button" class="sq-arrow sq-next" aria-label="${lang === 'fr' ? 'Suivant' : 'Next'}"><svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M6.4 2.6l4.5 4.5H1.8v1.8h9.1l-4.5 4.5 1.2 1.2 6-6 .6-.6-.6-.6-6-6-1.2 1.2Z"/></svg></button></div>
    <div class="sq-view"><div class="sq-strip" role="tablist" aria-label="${esc(L.homeServicesTitle)}"></div></div>
    <div class="sq-panel" role="tabpanel" aria-live="polite">${categories.map((c) => `<div class="sq-copy"><p><span class="sq-t">${esc(c[lang].title)}.</span> <span class="sq-d">${esc(c[lang].summary)}</span></p><a class="btn btn-primary" href="${href(lang, `/services/#${c.slug}`)}">${L.learnMore} ${arrow}</a></div>`).join('')}</div>
    <ul class="sq-data" hidden>${categories.map((c) => `<li data-img="${catImg(c)}" data-title="${esc(c[lang].title)}"></li>`).join('')}</ul>
  </div>`;
};

const founderBlock = (lang) => {
  const m = team[0]; if (!m) return '';
  const F = t[lang].founder;
  const M = m[lang];
  return `
<section class="section founder"><div class="wrap founder-in">
  <div class="founder-img" data-rv><img src="${ver('/assets/img/team/rodney-conseil.jpg')}" alt="${esc(m.name)}" loading="lazy"></div>
  <div class="founder-text" data-rv>
    <p class="eyebrow">${F.eyebrow}</p>
    <h2>${F.title}</h2>
    <p class="role">${esc(m[lang].role)}</p>
    <p>${esc(m[lang].bio)}</p>
    ${M.background ? `<p>${esc(M.background)}</p>` : ''}
    ${M.quote ? `<blockquote class="founder-quote">${lang === 'fr' ? `« ${esc(M.quote)} »` : `“${esc(M.quote)}”`}</blockquote>` : ''}
    ${(M.stats || []).length ? `<ul class="founder-stats">${M.stats.map((x) => { const [v, l] = x.split('|'); return `<li><strong>${esc(v)}</strong><span>${esc(l || '')}</span></li>`; }).join('')}</ul>` : ''}
    ${(M.expertise || []).length ? `<p class="founder-sub">${F.expertise}</p><ul class="founder-tags">${M.expertise.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
    <div class="actions"><a class="btn btn-primary" href="${bookUrl(lang)}" target="_blank" rel="noopener">${t[lang].contact.book}</a><a class="btn btn-outline" href="${href(lang, '/about/')}">${F.cta} ${arrow}</a></div>
  </div>
</div></section>`;
};
const methodBlock = (lang) => {
  const L = t[lang];
  const jetImg = (cls) => `<div class="taxi-jet${cls}" aria-hidden="true"><img class="taxi-jet-img" src="${ver('/assets/img/approach/jet.webp')}" alt="" decoding="async">${cls ? '' : '<span class="jl jl-port"></span><span class="jl jl-star"></span><span class="jl jl-strobe jl-sp"></span><span class="jl jl-strobe jl-ss"></span><span class="jl jl-beacon"></span>'}</div>`;
  return `
<section class="taxi" data-taxi aria-labelledby="taxi-title" style="--asphalt:url('${ver('/assets/img/approach/asphalt.webp')}')">
  <div class="taxi-stage">
    <div class="taxi-ground" aria-hidden="true"></div>
    <div class="taxi-shade" aria-hidden="true"></div>
    ${jetImg(' taxi-jet--shadow')}
    ${jetImg('')}
    <div class="taxi-copy">
      <p class="taxi-label">${L.methodTitle}</p>
      <h2 id="taxi-title">${L.taxiTitle.map((x) => `<span>${x}</span>`).join(' ')}</h2>
      <ol class="taxi-steps">${L.steps.map(([a, b], i) => `<li${i === 0 ? ' class="is-on is-now"' : ''}><h3><span>0${i + 1}</span>${a}</h3><p>${b}</p></li>`).join('')}</ol>
    </div>
  </div>
</section>`;
};

const clientsBlock = (lang) => `
<section class="section clients"><div class="wrap">
  <div class="sec-head"><h2>${t[lang].clientsTitle}</h2><p>${t[lang].clientsText}</p></div>
  <ul class="client-grid">${clientLogos.length ? clientLogos.map((c) => `<li class="logo"><img src="${ver(c.logo)}" alt="${esc(c.name)}"${logoStyle(c.logo)} loading="lazy"></li>`).join('') : clients.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>
</div></section>`;

const productCard = (lang, p) => `
<article class="card prod-card">
  <p class="tag">${esc(p[lang].tag)}</p>
  <h3>${esc(p[lang].name)}</h3>
  <p>${esc(p[lang].summary)}</p>
  <ul class="checks">${p[lang].points.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
  <a class="btn btn-outline" href="${p.url}" target="_blank" rel="noopener">${t[lang].openTool} ${icon('ext')}</a>
</article>`;

// ---------- pages ----------
for (const lang of LANGS) {
  const L = t[lang];

  // Home
  page({
    lang, path: '/', title: '',
    jsonld: { '@context': 'https://schema.org', '@type': 'ProfessionalService', name: "ACCOUNT'S CONSULTING", url: config.url, email: config.email, telephone: config.phones.map((p) => p.display), slogan: L.tagline, description: L.description, image: `${config.url}/assets/img/og.jpg`, areaServed: ['Africa', 'Europe'], knowsAbout: categories.map((c) => c[lang].title), founder: { '@type': 'Person', name: 'Rodney Fotsing' }, address: { '@type': 'PostalAddress', streetAddress: 'Rue Drouot, Akwa', addressLocality: 'Douala', addressCountry: 'CM' }, sameAs: config.socials.map((s) => s.url), logo: `${config.url}/assets/img/symbol.png` },
    body: `
<section class="hero"><div class="hero-bg" data-parallax="0.25"><img src="${pic(homeImages.hero, 'hero', PROVISIONAL.hero)}" alt="" fetchpriority="high"><video class="hero-video" autoplay muted loop playsinline preload="auto" aria-hidden="true" poster="${pic(homeImages.hero, 'hero', PROVISIONAL.hero)}"><source src="/assets/video/hero.mp4" type="video/mp4"></video></div><div class="wrap hero-in">
  <div class="hero-text">
    <p class="eyebrow light">${L.hero.eyebrow}</p>
    <h1>${L.hero.title}</h1>
    <p class="lead">${L.hero.text}</p>
    <div class="actions"><a class="btn btn-light" href="${href(lang, '/contact/')}">${L.hero.cta} ${arrow}</a><a class="btn btn-ghost" href="${href(lang, '/services/')}">${L.hero.cta2}</a></div>
  </div>
</div>
<div class="wrap stats">${L.stats.map(([n, l]) => `<div class="stat" data-rv><strong data-count="${esc(n)}">${n}</strong><span>${l}</span></div>`).join('')}</div>
</section>

<section class="section sq-section"><div class="wrap">
  <div class="sec-head"><h2>${L.homeServicesTitle}</h2><p>${L.homeServicesText}</p></div>
  ${squeezeBlock(lang)}
  <div class="sq-fallback">${categories.map((c) => catCard(lang, c)).join('')}</div>
</div></section>
${photoBand(pic(homeImages.band1, 'band-1', PROVISIONAL.band1), L.band1)}
${methodBlock(lang)}
${founderBlock(lang)}

<section class="section alt"><div class="wrap">
  <div class="sec-head row"><div><h2>${L.homeIndustriesTitle}</h2><p>${L.homeIndustriesText}</p></div><a class="link-arrow" href="${href(lang, '/industries/')}">${L.allIndustries} ${arrow}</a></div>
</div>
${industryWall(lang)}
</section>

<section class="section"><div class="wrap">
  <div class="sec-head row"><div><h2>${L.homeInsightsTitle}</h2><p>${L.homeInsightsText}</p></div><a class="link-arrow" href="${href(lang, '/insights/')}">${L.allInsights} ${arrow}</a></div>
  <div class="grid g3">${insights.slice(0, 3).map((a) => insightCard(lang, a)).join('')}</div>
</div></section>

<section class="section alt"><div class="wrap">
  <div class="sec-head row"><div><h2>${L.homeProductsTitle}</h2><p>${L.homeProductsText}</p></div><a class="link-arrow" href="${href(lang, '/digital-products/')}">${L.discover} ${arrow}</a></div>
  <div class="grid g2">${products.map((p) => productCard(lang, p)).join('')}</div>
</div></section>
${photoBand(pic(homeImages.band2, 'band-2', PROVISIONAL.band2), L.band2)}
${clientsMarquee(lang)}
${ctaBand(lang)}`,
  });

  // Services index
  page({
    lang, path: '/services/', title: L.nav.services, description: L.servicesLead,
    body: `${pageHead('', L.nav.services, L.servicesLead, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.services]]))}
<section class="section svc-cat-nav"><div class="wrap"><nav class="cat-chips" aria-label="${L.nav.services}">${categories.map((c, i) => `<a href="#${c.slug}"><span>0${i + 1}</span>${esc(c[lang].title)}</a>`).join('')}</nav></div></section>
${categories.map((c, i) => `<section class="section svc-cat${i % 2 ? ' alt' : ''}" id="${c.slug}"><div class="wrap">
  <div class="sec-head"><p class="eyebrow">0${i + 1}</p><h2>${esc(c[lang].title)}</h2><p>${esc(c[lang].summary)}</p></div>
  <div class="grid g3">${c.services.map((s) => serviceCard(lang, s, true)).join('')}</div>
</div></section>`).join('')}
<section class="section alt"><div class="wrap"><div class="sec-head"><h2>${L.howWeWork}</h2></div>
<ol class="steps">${L.steps.map(([a, b], i) => `<li><span class="num">0${i + 1}</span><h3>${a}</h3><p>${b}</p></li>`).join('')}</ol></div></section>
${ctaBand(lang)}`,
  });

  // Service pages
  for (const s of services) {
    const S = s[lang];
    const related = insights.filter((a) => a.topic === s.slug);
    page({
      lang, path: `/services/${s.slug}/`, title: S.title, description: S.summary, image: svcImg(s),
      jsonld: { '@context': 'https://schema.org', '@type': 'Service', name: S.title, description: S.summary, serviceType: catOf(s) ? catOf(s)[lang].title : S.title, inLanguage: lang, areaServed: ['Africa', 'Europe'], url: config.url + href(lang, `/services/${s.slug}/`), image: config.url + svcImg(s).split('?')[0], provider: { '@type': 'ProfessionalService', name: "ACCOUNT'S CONSULTING", url: config.url } },
      body: `${pageHead(catOf(s) ? catOf(s)[lang].title : L.nav.services, S.title, S.summary, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.services, '/services/'], ...(catOf(s) ? [[catOf(s)[lang].title, `/services/#${s.category}`]] : []), [S.short]]))}
${pageVisual(svcImg(s), S.title, s.image_focus)}
<section class="section"><div class="wrap two-col">
  <div class="prose">
    <p class="big">${esc(S.intro)}</p>
    ${S.note ? `<p class="svc-note">${esc(S.note)}</p>` : ''}
    <h2>${L.whatWeDo}</h2>
    <ul class="checks">${S.what.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
    <h2>${L.forWho}</h2>
    <p>${esc(S.audience)}</p>
  </div>
  <aside class="side-box">
    <h3>${L.deliverables}</h3>
    <ul class="checks">${S.deliverables.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
    <a class="btn btn-primary btn-block" href="${href(lang, '/contact/')}?service=${s.slug}">${L.nav.contact}</a>
  </aside>
</div></section>
<section class="section alt"><div class="wrap"><div class="sec-head"><h2>${L.howWeWork}</h2></div>
<ol class="steps">${L.steps.map(([a, b], i) => `<li><span class="num">0${i + 1}</span><h3>${a}</h3><p>${b}</p></li>`).join('')}</ol></div></section>
${related.length ? `<section class="section"><div class="wrap"><div class="sec-head"><h2>${L.relatedInsights}</h2></div><div class="grid g3">${related.map((a) => insightCard(lang, a)).join('')}</div></div></section>` : ''}
${ctaBand(lang)}`,
    });
  }

  // Industries index
  page({
    lang, path: '/industries/', title: L.nav.industries, description: L.industriesLead,
    body: `${pageHead('', L.nav.industries, L.industriesLead, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.industries]]))}
<section class="section alt wall-only">${industryWall(lang)}</section>
<section class="section"><div class="wrap"><div class="grid g3 ind-cards">${industries.map((i) => `
<a class="card ind-card has-img" href="${href(lang, `/industries/${i.slug}/`)}"><div class="card-img"><img src="${indImg(i)}" alt="" loading="lazy"></div><h3>${esc(i[lang].title)}</h3><p>${esc(i[lang].summary)}</p><span class="more">${L.learnMore} ${arrow}</span></a>`).join('')}</div></div></section>
${ctaBand(lang)}`,
  });

  // Industry pages
  industries.forEach((i, idx) => {
    const I = i[lang];
    const others = industries.filter((x) => x !== i).slice(idx % 18, (idx % 18) + 6);
    page({
      lang, path: `/industries/${i.slug}/`, title: I.title, description: I.summary, image: indImg(i),
      body: `${pageHead(L.nav.industries, I.title, I.summary, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.industries, '/industries/'], [I.title]]))}
${pageVisual(indImg(i), I.title)}
<section class="section"><div class="wrap">
  <div class="sec-head"><h2>${L.challenges}</h2></div>
  <ol class="steps">${I.challenges.map((c, k) => `<li><span class="num">0${k + 1}</span><p class="strong">${esc(c)}</p></li>`).join('')}</ol>
</div></section>
<section class="section alt"><div class="wrap">
  <div class="sec-head"><h2>${L.howWeHelp}</h2><p>${L.industryHelp}</p></div>
  <div class="grid g4">${featuredServices.map((s) => serviceCard(lang, s)).join('')}</div>
</div></section>
<section class="section"><div class="wrap">
  <div class="sec-head row"><h2>${L.otherIndustries}</h2><a class="link-arrow" href="${href(lang, '/industries/')}">${L.allIndustries} ${arrow}</a></div>
  <ul class="ind-list">${others.map((o) => `<li><a href="${href(lang, `/industries/${o.slug}/`)}">${esc(o[lang].title)} ${arrow}</a></li>`).join('')}</ul>
</div></section>
${ctaBand(lang)}`,
    });
  });

  // Insights index
  page({
    lang, path: '/insights/', title: L.nav.insights, description: L.homeInsightsText,
    body: `${pageHead('', L.nav.insights, L.homeInsightsText, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.insights]]))}
<section class="section"><div class="wrap">
  ${insightCard(lang, insights[0], true)}
  <div class="grid g3 mt">${insights.slice(1).map((a) => insightCard(lang, a)).join('')}</div>
</div></section>
${ctaBand(lang)}`,
  });

  // Articles
  for (const a of insights) {
    const A = a[lang];
    const svc = topicOf(a);
    const body = A.body || '';
    const more = insights.filter((x) => x !== a).slice(0, 3);
    page({
      lang, path: `/insights/${a.slug}/`, title: A.title, description: A.excerpt, type: 'article', image: insImg(a),
      jsonld: { '@context': 'https://schema.org', '@type': 'Article', headline: A.title, description: A.excerpt, image: config.url + insImg(a).split('?')[0], datePublished: a.date, inLanguage: lang, mainEntityOfPage: config.url + href(lang, `/insights/${a.slug}/`), author: { '@type': 'Organization', name: "ACCOUNT'S CONSULTING" }, publisher: { '@type': 'Organization', name: "ACCOUNT'S CONSULTING" } },
      body: `
<article>
<section class="page-head article-head"><div class="wrap narrow">
  ${crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.insights, '/insights/'], [svc[lang].short]])}
  <p class="eyebrow"><a href="${href(lang, `/services/${svc.slug}/`)}">${esc(svc[lang].short)}</a></p>
  <h1>${esc(A.title)}</h1>
  <p class="lead">${esc(A.excerpt)}</p>
  <p class="meta">${L.published} ${fmtDate(a.date, lang)} · ${a.minutes} ${L.minRead}</p>
</div></section>
<div class="wrap article-cover"><div class="pv-img" data-parallax="0.1"><img src="${insImg(a)}" alt=""></div></div>
<section class="section"><div class="wrap narrow prose article-body">${body}</div></section>
</article>
<section class="section alt"><div class="wrap"><div class="sec-head"><h2>${L.homeInsightsTitle}</h2></div><div class="grid g3">${more.map((x) => insightCard(lang, x)).join('')}</div></div></section>
${ctaBand(lang)}`,
    });
  }

  // Digital products
  page({
    lang, path: '/digital-products/', title: L.nav.products, description: L.homeProductsText,
    body: `${pageHead('', L.nav.products, L.homeProductsText, crumbs(lang, [['ACCOUNT\'S', '/'], [L.nav.products]]))}
<section class="section"><div class="wrap"><div class="grid g2">${products.map((p) => productCard(lang, p)).join('')}</div></div></section>
${ctaBand(lang)}`,
  });

  // About
  const A = L.about;
  page({
    lang, path: '/about/', title: A.title, description: A.lead,
    body: `${pageHead('', A.title, A.lead, crumbs(lang, [['ACCOUNT\'S', '/'], [A.title]]))}
<section class="section"><div class="wrap two-col">
  <div class="prose"><h2>${A.storyTitle}</h2>${A.story.map((p) => `<p>${p}</p>`).join('')}</div>
  <aside class="side-box mission"><img class="mission-img" src="${ver('/assets/img/team/equipe-accounts.jpg')}" alt="ACCOUNT'S team" loading="lazy"><p class="eyebrow">${A.missionTitle}</p><p class="quote">${A.mission}</p></aside>
</div></section>
${A.missions && A.missions.length ? `<section class="section alt"><div class="wrap"><div class="sec-head"><h2>${A.missionsTitle}</h2></div>
  <div class="grid g3">${A.missions.map(([h, p], i) => `<div class="value mission-item"><span class="num">${String(i + 1).padStart(2, '0')}</span><h3>${h}</h3><p>${p}</p></div>`).join('')}</div>
</div></section>` : ''}
<section class="section"><div class="wrap"><div class="sec-head"><h2>${A.valuesTitle}</h2></div>
  <div class="grid g4">${A.values.map(([h, p], i) => `<div class="value"><span class="num">${String(i + 1).padStart(2, '0')}</span><h3>${h}</h3><p>${p}</p></div>`).join('')}</div>
</div></section>
<section class="section alt"><div class="wrap"><div class="sec-head"><h2>${A.teamTitle}</h2><p>${A.teamText}</p></div>
  <div class="team-grid">${team.map((m) => `
  <article class="member">
    <div class="photo">${m.photo ? `<img src="${ver(m.photo)}" alt="${esc(m.name)}" loading="lazy">` : `<div class="ph"><span>${m.name.split(' ').map((w) => w[0]).join('')}</span><small>${L.photoSoon}</small></div>`}</div>
    <div><h3>${esc(m.name)}</h3><p class="role">${esc(m[lang].role)}</p>${m[lang].bio ? `<p>${esc(m[lang].bio)}</p>` : ""}</div>
  </article>`).join('')}</div>
</div></section>
${clientsBlock(lang)}
${ctaBand(lang)}`,
  });

  // Contact
  const C = L.contact;
  page({
    lang, path: '/contact/', title: C.title, description: C.lead,
    body: `${pageHead('', C.title, C.lead, crumbs(lang, [['ACCOUNT\'S', '/'], [C.title]]))}
<section class="section"><div class="wrap contact-grid">
  <form class="contact-form" id="contact-form" action="${config.formEndpoint}" method="POST" novalidate
        data-sending="${esc(C.sending)}" data-ok="${esc(C.ok)}" data-error="${esc(C.error)}" data-email="${config.email}">
    ${config.web3formsKey ? `<input type="hidden" name="access_key" value="${esc(config.web3formsKey)}">
    <input type="hidden" name="subject" value="${lang === 'en' ? 'New request from accounts-consulting.com' : 'Nouvelle demande depuis accounts-consulting.com'}">
    <input type="hidden" name="from_name" value="ACCOUNT'S CONSULTING - Website">` : `<input type="hidden" name="_subject" value="${lang === 'en' ? 'New request from the website' : 'Nouvelle demande depuis le site'}">
    <input type="hidden" name="_template" value="table">
    <input type="hidden" name="_captcha" value="false">`}
    <input type="hidden" name="language" value="${lang.toUpperCase()}">
    <input type="text" name="_honey" class="hp" tabindex="-1" autocomplete="off" aria-hidden="true">
    <div class="f-row">
      <label>${C.name} *<input name="name" required autocomplete="name"></label>
      <label>${C.email} *<input name="email" type="email" required autocomplete="email"></label>
    </div>
    <div class="f-row">
      <label>${C.phone}<input name="phone" type="tel" autocomplete="tel" placeholder="+237 …"></label>
      <label>${C.company}<input name="company" autocomplete="organization"></label>
    </div>
    <div class="f-row">
      <label>${C.country}<input name="country" autocomplete="country-name"></label>
      <label>${C.service}<select name="service"><option value="">${C.choose}</option>${categories.map((c) => `<optgroup label="${esc(c[lang].title)}">${c.services.map((s) => `<option value="${s.slug}">${esc(s[lang].title)}</option>`).join('')}</optgroup>`).join('')}<option value="digital-products">${L.nav.products}</option><option value="other">${C.other}</option></select></label>
    </div>
    <label>${C.message} *<textarea name="message" rows="6" required></textarea></label>
    <label class="check"><input type="checkbox" name="consent" value="yes" required> <span>${C.consent}</span></label>
    <button class="btn btn-primary" type="submit">${C.send}</button>
    <p class="form-status" role="status" aria-live="polite"></p>
  </form>
  <aside class="side-box contact-side">
    <div class="book-box"><div class="book-who"><img src="${ver('/assets/img/team/rodney-avatar.jpg')}" alt="" width="56" height="56"><div><strong>Rodney Fotsing</strong><small>${L.founder.role}</small></div></div><p>${C.bookText}</p><a class="btn btn-primary btn-block" href="${bookUrl(lang)}" target="_blank" rel="noopener">${C.book}</a></div>
    <h3>${C.direct}</h3>
    <ul class="contact-list">
      <li>${icon('mail')}<a href="mailto:${config.email}">${config.email}</a></li>
      ${config.phones.map((p) => `<li>${icon('phone')}<a href="tel:${p.tel}">${p.display}</a> <small>${lang === 'fr' && p.labelFr ? p.labelFr : p.label}</small></li>`).join('')}
      <li>${icon('phone')}<a href="https://wa.me/${config.whatsapp}" target="_blank" rel="noopener">${C.whatsapp}</a></li>
    </ul>
    <h3>${C.offices}</h3>
    <ul class="contact-list offices">${officeList(lang)}</ul>
    <h3>${C.follow}</h3>
    <div class="socials dark">${config.socials.map(social).join('')}</div>
  </aside>
</div></section>`,
  });

  // Legal pages
  for (const lp of legalPages(lang, config)) {
    page({
      lang, path: `/${lp.slug}/`, title: lp.title, description: lp.lead,
      body: `${pageHead('', lp.title, lp.lead, crumbs(lang, [['ACCOUNT\'S', '/'], [lp.title]]))}
<section class="section"><div class="wrap legal"><p class="updated">${lang === 'fr' ? 'Dernière mise à jour :' : 'Last updated:'} ${fmtDate(LEGAL_UPDATED, lang)}</p>
<div class="prose">${lp.sections.map(([h, html]) => `<h2>${h}</h2>${html}`).join('\n')}</div></div></section>`,
    });
  }

  // 404 (English at root only; Vercel serves /404.html)
  if (lang === 'en') {
    page({ lang, path: '/404.html', title: L.notFound.title, body: `${pageHead('404', L.notFound.title, L.notFound.text)}<section class="section"><div class="wrap"><a class="btn btn-primary" href="/">${L.notFound.back}</a> <a class="btn btn-outline" href="/fr/">Accueil en français</a></div></section>` });
  }
}

// sitemap and robots
const today = new Date().toISOString().slice(0, 10);
const enPath = (p) => (p.startsWith('/fr/') ? p.slice(3) : p);
writeFileSync(join(out, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n${pages.map((p) => { const e = enPath(p); return `  <url><loc>${config.url}${p}</loc><lastmod>${today}</lastmod><xhtml:link rel="alternate" hreflang="en" href="${config.url}${e}"/><xhtml:link rel="alternate" hreflang="fr" href="${config.url}${href('fr', e)}"/><xhtml:link rel="alternate" hreflang="x-default" href="${config.url}${e}"/></url>`; }).join('\n')}\n</urlset>\n`);
writeFileSync(join(out, 'robots.txt'), `User-agent: *\nAllow: /\nSitemap: ${config.url}/sitemap.xml\n`);
console.log(`Built ${pages.length} pages into dist/`);
