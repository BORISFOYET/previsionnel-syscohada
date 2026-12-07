# Calendrier de contenus Account's

Site de planification des shorts réseaux sociaux (TikTok, Instagram Reels, Facebook Reels, YouTube Shorts) :
calendrier de publication, planning de tournage, scripts complets (hook, présentation, problème, solution,
appel à l'action, textes à l'écran) et suivi d'avancement (à tourner, tournée, montée, publiée).

- Lecture : ouverte à qui a le lien (pages non indexées). Variable `CODE_LECTURE` pour exiger un code.
- Modification : mot de passe d'équipe (`MOT_DE_PASSE`). Chaque modification garde le prénom de son auteur.
- Base : PostgreSQL (Supabase, schéma `contenus`, rôle `contenus_app`) via `DATABASE_URL` et `DB_SCHEMA`.
  Au premier démarrage, la base est remplie avec `app/data/seed.json`.
- Les scripts d'origine sont dans `contenu/*.txt` ; `python outils/lire_contenu.py app/data/seed.json` regénère le JSON.
  Une fois le site en ligne, c'est la base qui fait foi : les modifications se font sur le site.

## Local

    pip install -r requirements.txt pytest
    MOT_DE_PASSE=test uvicorn app.main:app --reload
    python -m pytest -q tests

## Vercel

Projet `calendrier-contenus-accounts`, Root Directory `calendrier-contenus`, variables `DATABASE_URL`, `DB_SCHEMA`,
`SECRET_KEY`, `MOT_DE_PASSE` (et `CODE_LECTURE` en option).
