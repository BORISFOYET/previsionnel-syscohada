# Site ACCOUNT'S CONSULTING

Site vitrine bilingue (anglais par défaut, français sous `/fr/`), statique, sans dépendance.

- `node build.mjs` génère le site dans `dist/` (Vercel le fait à chaque déploiement).
- Aperçu local : `node build.mjs && python3 -m http.server -d dist 8000`.

## Modifier les contenus

Éditeur en ligne : https://app.pagescms.org → dépôt previsionnel-syscohada → branche main → groupe « Site ACCOUNT'S CONSULTING ». Chaque enregistrement crée un commit et Vercel republie le site en 1 minute environ. Les menus et boutons restent dans `content/site.mjs`.


| Quoi | Fichier |
| --- | --- |
| Textes, coordonnées, clients, produits, équipe | `content/*.json` (via Pages CMS) |
| Services | `content/services/*.json` |
| Secteurs | `content/industries/*.json` |
| Articles | `content/insights/*.json` |
| Couleurs et mise en page | `assets/style.css` |

Photo de Rodney : Pages CMS → Équipe → Photo (les images vont dans `assets/img/uploads/`).

## Formulaire de contact

Les messages partent par FormSubmit (formsubmit.co) vers contact@accounts-diaspo.com.
**Une seule fois** : envoyer un premier message depuis la page Contact, puis cliquer sur le lien
« Activate form » reçu à contact@accounts-diaspo.com. Les messages suivants arrivent directement.

## Vercel

Projet Vercel relié à ce dépôt avec **Root Directory = `accounts-consulting`**.
Quand un nom de domaine sera acheté : l'ajouter dans Vercel, puis mettre à jour `config.url` dans `content/site.mjs`.
