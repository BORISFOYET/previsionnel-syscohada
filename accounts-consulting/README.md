# Site ACCOUNT'S CONSULTING

Site vitrine bilingue (anglais par défaut, français sous `/fr/`), statique, sans dépendance.

- `node build.mjs` génère le site dans `dist/` (Vercel le fait à chaque déploiement).
- Aperçu local : `node build.mjs && python3 -m http.server -d dist 8000`.

## Modifier les contenus

| Quoi | Fichier |
| --- | --- |
| Contacts, réseaux, clients, produits, équipe, textes de l'interface | `content/site.mjs` |
| Services (4 pages) | `content/services.mjs` |
| Secteurs (menu, liste, pages) | `content/industries.mjs` |
| Articles (Insights / Publications) | `content/insights.mjs` |
| Couleurs et mise en page | `assets/style.css` |

Photo de Rodney : déposer l'image dans `assets/img/team/` et renseigner `photo` dans `content/site.mjs`.

## Formulaire de contact

Les messages partent par FormSubmit (formsubmit.co) vers contact@accounts-diaspo.com.
**Une seule fois** : envoyer un premier message depuis la page Contact, puis cliquer sur le lien
« Activate form » reçu à contact@accounts-diaspo.com. Les messages suivants arrivent directement.

## Vercel

Projet Vercel relié à ce dépôt avec **Root Directory = `accounts-consulting`**.
Quand un nom de domaine sera acheté : l'ajouter dans Vercel, puis mettre à jour `config.url` dans `content/site.mjs`.
