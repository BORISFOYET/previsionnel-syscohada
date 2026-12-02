"""Séminaire business plan : page de présentation, formulaire de candidature qualifiant, redirection vers Chariow."""
import asyncio
import os
import re
from datetime import datetime, timezone

import httpx
import yaml
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from pathlib import Path

router = APIRouter()
tpl = Jinja2Templates(directory=Path(__file__).resolve().parent / 'templates')

# Les textes et les infos pratiques de la page sont dans app/content/seminaire.yml, modifiable depuis Pages CMS.
CONTENU = Path(__file__).resolve().parent / 'content' / 'seminaire.yml'
WEBHOOK = os.environ.get('SEMINAIRE_WEBHOOK', 'https://script.google.com/macros/s/AKfycby8tTpKJBLI9ZN4mWkU7We-SFrmod5qZ4a2oxsb8KeC1U_9_8GmsdmOQNda_K42EUSk/exec')  # Google Apps Script qui ajoute une ligne à la feuille
PIXEL_META = os.environ.get('PIXEL_META', '1125923300431099')
THEMES = ('sobre', 'clair', 'or', 'accounts')
THEME = os.environ.get('SEMINAIRE_THEME', 'clair')  # ambiance de couleurs ; ?theme=… dans l'adresse pour comparer
# Une variable d'environnement non vide remplace la valeur du fichier (utile pour tester).
SURCHARGES = {'lien_paiement': 'SEMINAIRE_URL_CHARIOW', 'code_promo': 'SEMINAIRE_CODE_PROMO', 'lieu': 'SEMINAIRE_LIEU',
              'video_youtube': 'SEMINAIRE_VIDEO', 'whatsapp': 'SEMINAIRE_WHATSAPP'}


def id_youtube(v):
    """Accepte l'identifiant seul ou n'importe quel lien YouTube (youtu.be, watch?v=, shorts, embed)."""
    v = (v or '').strip()
    m = re.search(r'(?:youtu\.be/|[?&]v=|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})', v)
    return m.group(1) if m else v


def contenu():
    """Relit le fichier à chaque appel : une modification dans Pages CMS s'applique dès le redéploiement."""
    c = yaml.safe_load(CONTENU.read_text(encoding='utf-8'))
    i = c['infos']
    for cle, var in SURCHARGES.items():
        if os.environ.get(var):
            i[cle] = os.environ[var]
    s = {'debut': i['debut'], 'lieu': i.get('lieu') or '', 'places': int(i['places']), 'prix': int(i['prix']),
         'prix_lancement': int(i['prix_lancement']), 'nb_lancement': int(i['nb_lancement']),
         'video': id_youtube(i.get('video_youtube'))}
    return c, s, i


def mise_en_forme(texte, s):
    """Échappe le HTML, remplace {places}… puis **gras** et *couleur*."""
    t = str(escape(texte or ''))
    for k in ('places', 'debut', 'lieu', 'nb_lancement'):
        t = t.replace('{' + k + '}', str(escape(s[k])))
    t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
    t = re.sub(r'\*(.+?)\*', r'<span class="acc">\1</span>', t)
    return Markup(t)


CHOIX = {
    'stade': ['Une idée', 'Un projet en préparation', 'Une entreprise de moins de 2 ans', 'Une entreprise de plus de 2 ans'],
    'objectif': ['Obtenir un crédit bancaire', 'Répondre à une subvention ou un appel à projets',
                 'Convaincre un associé ou un investisseur', 'Y voir clair avant de me lancer'],
    'delai': ['Dans les 3 mois', 'Dans 3 à 6 mois', 'Plus tard, je ne sais pas'],
    'presence': ['Oui', 'Pas sûr', 'Non'],
    'engagement': ['Oui', 'Cela dépend du prix', 'Non, je cherche du gratuit'],
}


def qualifier(d):
    """Retenu si présent au séminaire (ou incertain), prêt à investir et projet décrit sérieusement."""
    motifs = []
    if d.get('presence') == 'Non':
        motifs.append('indisponible')
    if d.get('engagement') == 'Non, je cherche du gratuit':
        motifs.append('cherche du gratuit')
    return not motifs, motifs


def nettoyer(brut):
    d = {k: str(brut.get(k, '')).strip()[:600] for k in
         ['nom', 'whatsapp', 'ville', 'projet', 'stade', 'objectif', 'delai', 'presence', 'engagement',
          'utm_source', 'utm_campaign', 'utm_content']}
    manquants = [k for k in ['nom', 'whatsapp', 'ville', 'projet'] if not d[k]]
    manquants += [k for k, opts in CHOIX.items() if d[k] not in opts]
    return d, manquants


async def enregistrer(ligne):
    if not WEBHOOK:
        print('[seminaire] candidature (aucune feuille configurée) :', ligne, flush=True)
        return
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
            await c.post(WEBHOOK, json=ligne)
    except httpx.HTTPError as e:
        print('[seminaire] échec envoi feuille :', e, ligne, flush=True)


def theme(request):
    t = request.query_params.get('theme', THEME)
    return t if t in THEMES else THEME


@router.get('/seminaire', response_class=HTMLResponse)
def page(request: Request):
    c, s, i = contenu()
    return tpl.TemplateResponse(request, 'seminaire.html', {
        'c': c, 's': s, 'f': lambda t: mise_en_forme(t, s), 'pixel': PIXEL_META,
        'whatsapp': i.get('whatsapp') or '', 'theme': theme(request)})


@router.get('/seminaire/candidature', response_class=HTMLResponse)
def quiz(request: Request):
    c, s, i = contenu()
    return tpl.TemplateResponse(request, 'seminaire_quiz.html', {
        's': s, 'choix': CHOIX, 'pixel': PIXEL_META, 'whatsapp': i.get('whatsapp') or '', 'theme': theme(request)})


@router.post('/seminaire/candidature')
async def candidature(request: Request):
    try:
        brut = await request.json()
    except ValueError:
        return JSONResponse({'erreur': 'Formulaire illisible.'}, 400)
    d, manquants = nettoyer(brut)
    if manquants:
        return JSONResponse({'erreur': 'Merci de répondre à toutes les questions.', 'champs': manquants}, 400)
    retenu, motifs = qualifier(d)
    ligne = {'date': datetime.now(timezone.utc).isoformat(timespec='seconds'), **d,
             'statut': 'Qualifié' if retenu else 'Non retenu', 'motifs': ', '.join(motifs)}
    await asyncio.shield(enregistrer(ligne))
    if not retenu:
        return {'retenu': False}
    i = contenu()[2]
    return {'retenu': True, 'paiement': i.get('lien_paiement') or '', 'code': i.get('code_promo') or ''}
