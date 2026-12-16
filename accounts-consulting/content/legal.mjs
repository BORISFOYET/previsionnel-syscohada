// Legal pages (legal notice, privacy policy, cookies). Company details come from settings.json (Pages CMS:
// « Coordonnées et réseaux » → « Informations légales »); a field left empty is simply not shown.
export const LEGAL_UPDATED = '2026-12-16';

export function legalPages(lang, config) {
  const L = config.legal || {};
  const company = L.company || "ACCOUNT'S SARL";
  const mail = `<a href="mailto:${config.email}">${config.email}</a>`;
  const phones = config.phones.map((p) => p.display).join(' / ');
  const addr = config.address[lang];
  const fr = lang === 'fr';
  const id = [
    L.legal_form && (fr ? `Forme juridique : ${L.legal_form}` : `Legal form: ${L.legal_form}`),
    L.capital && (fr ? `Capital social : ${L.capital}` : `Share capital: ${L.capital}`),
    L.rccm && `RCCM : ${L.rccm}`,
    L.niu && (fr ? `NIU (numéro d'identifiant unique) : ${L.niu}` : `Taxpayer number (NIU): ${L.niu}`),
  ].filter(Boolean);
  const li = (a) => `<ul>${a.map((x) => `<li>${x}</li>`).join('')}</ul>`;

  if (!fr) return [
    { slug: 'legal-notice', title: 'Legal notice', lead: 'Information about the publisher and the host of this website.', sections: [
      ['Publisher', `<p>This website is published by <strong>${company}</strong>, trading as ACCOUNT'S CONSULTING.</p>${li([...id, `Registered office: ${addr}`, `Email: ${mail}`, `Phone: ${phones}`])}${L.publisher ? `<p>Director of publication: ${L.publisher}.</p>` : ''}`],
      ['Hosting', '<p>Vercel Inc., 440 N Barranca Ave #4133, Covina, CA 91723, United States — <a href="https://vercel.com" target="_blank" rel="noopener">vercel.com</a>.</p>'],
      ['Intellectual property', `<p>The texts, logo, visual identity and other content of this website belong to ${company} or are used with permission. Any reproduction or reuse, in whole or in part, requires our prior written consent.</p>`],
      ['Content and liability', '<p>The information on this website is general and is not personal advice. Tax, accounting and legal rules change and differ from one country to another: contact us before making a decision based on it. We are not responsible for the content of external websites linked from this site.</p>'],
      ['Personal data', '<p>How we handle your data is explained in our <a href="/privacy/">privacy policy</a> and our <a href="/cookies/">cookie policy</a>.</p>'],
    ] },
    { slug: 'privacy', title: 'Privacy policy', lead: 'What personal data we collect through this website, why, and what your rights are.', sections: [
      ['Who is responsible', `<p>${company} (ACCOUNT'S CONSULTING), ${addr}, is responsible for the processing of your personal data. For any question: ${mail}.</p>`],
      ['What we collect', li([
        '<strong>Contact form:</strong> your name, email, and optionally your phone number, company, country, the service you are interested in and your message.',
        '<strong>Direct contact:</strong> the information you send us by email, phone or WhatsApp.',
        '<strong>Audience measurement:</strong> anonymous, aggregated statistics (pages viewed, country, type of device, referring site), without cookies and without identifying you.',
      ])],
      ['Why we use it', li([
        'To reply to your request, prepare a proposal and follow up on it (steps taken at your request before a possible engagement).',
        'To manage our relationship with you if you become a client (performance of the contract and legal obligations, in particular accounting).',
        'To understand how the website is used and improve it (our legitimate interest).',
      ]) + '<p>We do not sell your data and we do not use it for advertising.</p>'],
      ['Who receives it', `<p>Only the ACCOUNT'S team members who handle your request. We use service providers who process data on our behalf: Vercel (hosting and audience measurement), FormSubmit (forwards the contact form to our mailbox) and our email provider. If you write to us on WhatsApp, WhatsApp (Meta) also processes your messages under its own policy. These providers may process data outside your country, including in the United States.</p>`],
      ['How long we keep it', li([
        'Requests that do not lead to an engagement: up to 3 years after our last contact.',
        'Client data: for the duration of the engagement, then as long as required by law (for example for accounting records).',
        'Audience statistics: aggregated and anonymous.',
      ])],
      ['Your rights', `<p>You can ask to access, correct or delete your data, object to or restrict its use, or receive a copy of it. Write to ${mail}; we reply within one month. You can also lodge a complaint with the data protection authority of your country (in France, the CNIL — <a href="https://www.cnil.fr" target="_blank" rel="noopener">cnil.fr</a>).</p>`],
      ['Security', '<p>The website is served over HTTPS and access to your data is limited to the people who need it.</p>'],
      ['Changes', '<p>We may update this policy. The date of the latest version is shown at the top of this page.</p>'],
    ] },
    { slug: 'cookies', title: 'Cookies', lead: 'This website does not use advertising or tracking cookies.', sections: [
      ['No tracking cookies', '<p>We do not place advertising, social media or tracking cookies on your device. That is why no cookie banner is shown.</p>'],
      ['Audience measurement without cookies', '<p>We use Vercel Web Analytics to count visits. It does not use cookies and does not follow you from one site to another: visitors are counted from a temporary, anonymous identifier that is not kept beyond the day, and we only see aggregated statistics.</p>'],
      ['Fonts', '<p>The fonts of this website are served from our own server. No request is sent to Google or any other font provider.</p>'],
      ['External links', '<p>Links to our social networks, WhatsApp, booking page or digital products take you to other websites, which may use their own cookies under their own policies.</p>'],
      ['Your browser', '<p>You can at any time view and delete cookies from your browser settings.</p>'],
    ] },
  ];

  return [
    { slug: 'legal-notice', title: 'Mentions légales', lead: "Informations sur l'éditeur et l'hébergeur de ce site.", sections: [
      ['Éditeur', `<p>Ce site est édité par <strong>${company}</strong>, sous le nom commercial ACCOUNT'S CONSULTING.</p>${li([...id, `Siège : ${addr}`, `E-mail : ${mail}`, `Téléphone : ${phones}`])}${L.publisher ? `<p>Directeur de la publication : ${L.publisher}.</p>` : ''}`],
      ['Hébergement', '<p>Vercel Inc., 440 N Barranca Ave #4133, Covina, CA 91723, États-Unis — <a href="https://vercel.com" target="_blank" rel="noopener">vercel.com</a>.</p>'],
      ['Propriété intellectuelle', `<p>Les textes, le logo, l'identité visuelle et les autres contenus de ce site appartiennent à ${company} ou sont utilisés avec autorisation. Toute reproduction ou réutilisation, totale ou partielle, nécessite notre accord écrit préalable.</p>`],
      ['Contenus et responsabilité', "<p>Les informations de ce site sont générales et ne constituent pas un conseil personnalisé. Les règles fiscales, comptables et juridiques évoluent et varient d'un pays à l'autre : contactez-nous avant de prendre une décision sur cette base. Nous ne sommes pas responsables du contenu des sites externes vers lesquels ce site renvoie.</p>"],
      ['Données personnelles', '<p>Le traitement de vos données est expliqué dans notre <a href="/fr/privacy/">politique de confidentialité</a> et notre <a href="/fr/cookies/">politique cookies</a>.</p>'],
    ] },
    { slug: 'privacy', title: 'Politique de confidentialité', lead: 'Les données personnelles que nous recueillons sur ce site, pourquoi, et quels sont vos droits.', sections: [
      ['Responsable du traitement', `<p>${company} (ACCOUNT'S CONSULTING), ${addr}, est responsable du traitement de vos données personnelles. Pour toute question : ${mail}.</p>`],
      ['Données recueillies', li([
        "<strong>Formulaire de contact :</strong> votre nom, votre e-mail et, si vous les indiquez, votre téléphone, votre entreprise, votre pays, le service qui vous intéresse et votre message.",
        '<strong>Contact direct :</strong> les informations que vous nous envoyez par e-mail, téléphone ou WhatsApp.',
        "<strong>Mesure d'audience :</strong> des statistiques anonymes et agrégées (pages vues, pays, type d'appareil, site de provenance), sans cookie et sans vous identifier.",
      ])],
      ['Pourquoi nous les utilisons', li([
        'Répondre à votre demande, préparer une proposition et en assurer le suivi (mesures prises à votre demande avant une éventuelle mission).',
        'Gérer notre relation si vous devenez client (exécution du contrat et obligations légales, notamment comptables).',
        "Comprendre l'utilisation du site pour l'améliorer (notre intérêt légitime).",
      ]) + '<p>Nous ne vendons pas vos données et ne les utilisons pas à des fins publicitaires.</p>'],
      ['Destinataires', "<p>Seuls les membres de l'équipe ACCOUNT'S qui traitent votre demande. Nous faisons appel à des prestataires qui traitent des données pour notre compte : Vercel (hébergement et mesure d'audience), FormSubmit (transmet le formulaire à notre messagerie) et notre fournisseur de messagerie. Si vous nous écrivez sur WhatsApp, WhatsApp (Meta) traite aussi vos messages selon sa propre politique. Ces prestataires peuvent traiter des données hors de votre pays, notamment aux États-Unis.</p>"],
      ['Durée de conservation', li([
        "Demandes sans suite : jusqu'à 3 ans après notre dernier échange.",
        'Données clients : pendant la mission, puis aussi longtemps que la loi l\'exige (par exemple pour les pièces comptables).',
        "Statistiques d'audience : agrégées et anonymes.",
      ])],
      ['Vos droits', `<p>Vous pouvez demander l'accès à vos données, leur rectification ou leur suppression, vous opposer à leur utilisation ou la limiter, et en recevoir une copie. Écrivez à ${mail} ; nous répondons sous un mois. Vous pouvez aussi saisir l'autorité de protection des données de votre pays (en France, la CNIL — <a href="https://www.cnil.fr" target="_blank" rel="noopener">cnil.fr</a>).</p>`],
      ['Sécurité', "<p>Le site est servi en HTTPS et l'accès à vos données est limité aux personnes qui en ont besoin.</p>"],
      ['Modifications', '<p>Cette politique peut évoluer. La date de la dernière version figure en haut de cette page.</p>'],
    ] },
    { slug: 'cookies', title: 'Cookies', lead: "Ce site n'utilise pas de cookies publicitaires ni de traçage.", sections: [
      ['Pas de cookies de traçage', "<p>Nous ne déposons sur votre appareil aucun cookie publicitaire, de réseau social ou de traçage. C'est pourquoi aucun bandeau cookies n'est affiché.</p>"],
      ["Mesure d'audience sans cookie", "<p>Nous utilisons Vercel Web Analytics pour compter les visites. Cet outil n'utilise pas de cookie et ne vous suit pas d'un site à l'autre : les visiteurs sont comptés à partir d'un identifiant temporaire et anonyme qui n'est pas conservé au-delà de la journée, et nous ne voyons que des statistiques agrégées.</p>"],
      ['Polices de caractères', "<p>Les polices de ce site sont servies depuis notre propre serveur. Aucune requête n'est envoyée à Google ni à un autre fournisseur de polices.</p>"],
      ['Liens externes', '<p>Les liens vers nos réseaux sociaux, WhatsApp, la page de prise de rendez-vous ou nos produits digitaux vous mènent sur d\'autres sites, qui peuvent utiliser leurs propres cookies selon leurs politiques.</p>'],
      ['Votre navigateur', '<p>Vous pouvez à tout moment consulter et supprimer les cookies depuis les réglages de votre navigateur.</p>'],
    ] },
  ];
}
