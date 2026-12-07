"""Calendrier de contenus Account's : shorts réseaux sociaux, scripts et planning de tournage.

Lecture : ouverte à toute personne qui a le lien (ou protégée par CODE_LECTURE si la variable existe).
Modification : réservée aux personnes qui ont le mot de passe d'édition (MOT_DE_PASSE).
"""
import csv
import datetime as dt
import hashlib
import hmac
import io
import os
import time
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select

from .db import CATEGORIES, CHAMPS_SCRIPT, PRODUITS, STATUTS, date_tournage_par_defaut, moteur, videos

ICI = Path(__file__).parent
app = FastAPI(title="Calendrier de contenus Account's", docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=ICI / 'static'), name='static')
tpl = Jinja2Templates(directory=ICI / 'templates')

JOURS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre',
        'novembre', 'décembre']
DUREE_SESSION = 60 * 60 * 24 * 30


def date_fr(d, annee=False):
    if not d:
        return ''
    s = f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"
    return s + (f" {d.year}" if annee else '')


def duree(v):
    mots = sum(len((v[k] or '').split()) for k in ('hook', 'presentation', 'probleme', 'solution', 'cta'))
    s = round(mots / 2.6)
    return f"{s // 60} min {s % 60:02d}"


tpl.env.filters['date_fr'] = date_fr
tpl.env.globals.update(STATUTS=dict(STATUTS), CATEGORIES=dict(CATEGORIES), PRODUITS=dict(PRODUITS), duree=duree,
                       LISTE_STATUTS=STATUTS, LISTE_CATEGORIES=CATEGORIES, LISTE_PRODUITS=PRODUITS)


# ---------- accès ----------
def _secret():
    return (os.environ.get('SECRET_KEY') or 'dev-secret').encode()


def _signer(valeur):
    return valeur + '|' + hmac.new(_secret(), valeur.encode(), hashlib.sha256).hexdigest()


def _verifier(jeton):
    if not jeton or '|' not in jeton:
        return None
    valeur, _, sig = jeton.rpartition('|')
    if not hmac.compare_digest(sig, hmac.new(_secret(), valeur.encode(), hashlib.sha256).hexdigest()):
        return None
    return valeur


def editeur(request: Request):
    v = _verifier(request.cookies.get('edition'))
    if not v:
        return None
    nom, _, exp = v.rpartition(':')
    try:
        return nom if int(exp) > time.time() else None
    except ValueError:
        return None


def exiger_editeur(request: Request):
    nom = editeur(request)
    if not nom:
        raise HTTPException(status_code=303, headers={'Location': '/connexion?suite=' + request.url.path})
    return nom


@app.middleware('http')
async def lecture_protegee(request: Request, call_next):
    code = os.environ.get('CODE_LECTURE')
    libre = request.url.path.startswith(('/static', '/acces', '/sante', '/robots.txt'))
    if code and not libre and _verifier(request.cookies.get('lecture')) != 'ok':
        return RedirectResponse('/acces', status_code=303)
    rep = await call_next(request)
    rep.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return rep


def rendu(request, nom, **ctx):
    return tpl.TemplateResponse(request, nom, {'editeur': editeur(request), 'chemin': request.url.path, **ctx})


# ---------- pages ----------
def _toutes(**filtres):
    q = select(videos).order_by(videos.c.date_publication, videos.c.id)
    if filtres.get('categorie'):
        q = q.where(videos.c.categorie == filtres['categorie'])
    if filtres.get('statut'):
        q = q.where(videos.c.statut == filtres['statut'])
    with moteur().connect() as cx:
        lignes = [dict(r._mapping) for r in cx.execute(q)]
    t = (filtres.get('q') or '').strip().lower()
    if t:
        lignes = [v for v in lignes if t in ' '.join(str(v[k] or '') for k in
                                                     ('titre', 'pays', 'lieu', 'hook', 'probleme', 'solution')).lower()]
    return lignes


def _une(vid):
    with moteur().connect() as cx:
        r = cx.execute(select(videos).where(videos.c.id == vid)).first()
    if not r:
        raise HTTPException(404, 'Vidéo introuvable')
    return dict(r._mapping)


@app.get('/', response_class=HTMLResponse)
def calendrier(request: Request, categorie: str = '', statut: str = '', q: str = ''):
    lignes = _toutes(categorie=categorie, statut=statut, q=q)
    semaines = OrderedDict()
    for v in lignes:
        d = v['date_publication']
        lundi = d - dt.timedelta(days=d.weekday())
        semaines.setdefault(lundi, []).append(v)
    tout = _toutes()
    compte = {s: sum(1 for v in tout if v['statut'] == s) for s, _ in STATUTS}
    aujourdhui = dt.date.today()
    prochaine = next((v for v in tout if v['date_publication'] >= aujourdhui), None)
    prochain_tournage = min((v['date_tournage'] for v in tout
                             if v['date_tournage'] and v['date_tournage'] >= aujourdhui and v['statut'] == 'a_tourner'),
                            default=None)
    return rendu(request, 'calendrier.html', semaines=semaines, total=len(tout), compte=compte,
                 filtres={'categorie': categorie, 'statut': statut, 'q': q}, prochaine=prochaine,
                 prochain_tournage=prochain_tournage, aujourdhui=aujourdhui, nb=len(lignes))


@app.get('/tournages', response_class=HTMLResponse)
def tournages(request: Request):
    jours = OrderedDict()
    for v in sorted(_toutes(), key=lambda v: (v['date_tournage'] or dt.date.max, v['date_publication'])):
        jours.setdefault(v['date_tournage'], []).append(v)
    return rendu(request, 'tournages.html', jours=jours, aujourdhui=dt.date.today())


@app.get('/tournage/{jour}', response_class=HTMLResponse)
def tournage_jour(request: Request, jour: str):
    try:
        d = dt.date.fromisoformat(jour)
    except ValueError:
        raise HTTPException(404)
    lignes = [v for v in _toutes() if v['date_tournage'] == d]
    return rendu(request, 'impression.html', videos_=lignes, titre=f"Tournage du {date_fr(d, True)}",
                 sous_titre=f"{len(lignes)} vidéo(s) à tourner au bureau.")


@app.get('/video/{vid}', response_class=HTMLResponse)
def fiche(request: Request, vid: int):
    v = _une(vid)
    tout = _toutes()
    ids = [x['id'] for x in tout]
    i = ids.index(vid)
    return rendu(request, 'video.html', v=v, prec=tout[i - 1] if i > 0 else None,
                 suiv=tout[i + 1] if i + 1 < len(tout) else None)


@app.get('/video/{vid}/imprimer', response_class=HTMLResponse)
def imprimer(request: Request, vid: int):
    v = _une(vid)
    return rendu(request, 'impression.html', videos_=[v], titre=v['titre'], sous_titre='', seule=True)


# ---------- modification ----------
def _valeurs_formulaire(form):
    def dte(k, requis=False):
        s = (form.get(k) or '').strip()
        if not s:
            if requis:
                raise HTTPException(400, 'Date de publication obligatoire')
            return None
        return dt.date.fromisoformat(s)
    val = {'date_publication': dte('date_publication', True), 'date_tournage': dte('date_tournage'),
           'categorie': form.get('categorie') if form.get('categorie') in dict(CATEGORIES) else 'entrepreneurs',
           'titre': (form.get('titre') or '').strip()[:200] or 'Sans titre',
           'pays': (form.get('pays') or '').strip()[:80], 'lieu': (form.get('lieu') or '').strip()[:160],
           'produit': form.get('produit') if form.get('produit') in dict(PRODUITS) else '',
           'statut': form.get('statut') if form.get('statut') in dict(STATUTS) else 'a_tourner',
           'notes': (form.get('notes') or '').strip(), 'lien': (form.get('lien') or '').strip()[:300]}
    for k in CHAMPS_SCRIPT:
        val[k] = (form.get(k) or '').replace('\r\n', '\n').strip()
    if not val['date_tournage']:
        val['date_tournage'] = date_tournage_par_defaut(val['date_publication'])
    return val


@app.get('/video/{vid}/modifier', response_class=HTMLResponse)
def modifier_form(request: Request, vid: int):
    exiger_editeur(request)
    return rendu(request, 'formulaire.html', v=_une(vid), nouveau=False)


@app.post('/video/{vid}/modifier')
async def modifier(request: Request, vid: int):
    nom = exiger_editeur(request)
    _une(vid)
    val = _valeurs_formulaire(await request.form())
    with moteur().begin() as cx:
        cx.execute(videos.update().where(videos.c.id == vid).values(**val, maj_par=nom, maj_le=func.now()))
    return RedirectResponse(f'/video/{vid}?ok=1', status_code=303)


@app.post('/video/{vid}/statut')
def changer_statut(request: Request, vid: int, statut: str = Form(...), retour: str = Form('')):
    nom = exiger_editeur(request)
    if statut not in dict(STATUTS):
        raise HTTPException(400)
    with moteur().begin() as cx:
        cx.execute(videos.update().where(videos.c.id == vid).values(statut=statut, maj_par=nom, maj_le=func.now()))
    return RedirectResponse(retour if retour.startswith('/') else f'/video/{vid}', status_code=303)


@app.get('/ajouter', response_class=HTMLResponse)
def ajouter_form(request: Request):
    exiger_editeur(request)
    return rendu(request, 'formulaire.html', nouveau=True,
                 v={'date_publication': None, 'date_tournage': None, 'categorie': 'entrepreneurs', 'titre': '',
                    'pays': '', 'lieu': '', 'produit': '', 'statut': 'a_tourner', 'notes': '', 'lien': '',
                    **{k: '' for k in CHAMPS_SCRIPT}})


@app.post('/ajouter')
async def ajouter(request: Request):
    nom = exiger_editeur(request)
    val = _valeurs_formulaire(await request.form())
    with moteur().begin() as cx:
        vid = cx.execute(videos.insert().values(**val, maj_par=nom).returning(videos.c.id)).scalar()
    return RedirectResponse(f'/video/{vid}?ok=1', status_code=303)


@app.post('/video/{vid}/supprimer')
def supprimer(request: Request, vid: int, confirmation: str = Form('')):
    exiger_editeur(request)
    if confirmation != 'SUPPRIMER':
        return RedirectResponse(f'/video/{vid}/modifier?erreur=confirmation', status_code=303)
    with moteur().begin() as cx:
        cx.execute(videos.delete().where(videos.c.id == vid))
    return RedirectResponse('/?supprime=1', status_code=303)


# ---------- connexion ----------
@app.get('/connexion', response_class=HTMLResponse)
def connexion_form(request: Request, suite: str = '/'):
    return rendu(request, 'connexion.html', suite=suite, erreur=None,
                 actif=bool(os.environ.get('MOT_DE_PASSE')))


@app.post('/connexion')
def connexion(request: Request, nom: str = Form(...), mot_de_passe: str = Form(...), suite: str = Form('/')):
    attendu = os.environ.get('MOT_DE_PASSE')
    if not attendu or not hmac.compare_digest(mot_de_passe.encode(), attendu.encode()):
        time.sleep(1)
        return rendu(request, 'connexion.html', suite=suite, actif=bool(attendu),
                     erreur='Mot de passe incorrect.')
    nom = (nom.strip() or 'Équipe')[:40].replace('|', ' ').replace(':', ' ')
    rep = RedirectResponse(suite if suite.startswith('/') else '/', status_code=303)
    rep.set_cookie('edition', _signer(f"{nom}:{int(time.time()) + DUREE_SESSION}"), max_age=DUREE_SESSION,
                   httponly=True, samesite='lax', secure=request.url.scheme == 'https')
    return rep


@app.get('/deconnexion')
def deconnexion():
    rep = RedirectResponse('/', status_code=303)
    rep.delete_cookie('edition')
    return rep


@app.get('/acces', response_class=HTMLResponse)
def acces_form(request: Request):
    return rendu(request, 'acces.html', erreur=None)


@app.post('/acces')
def acces(request: Request, code: str = Form(...)):
    attendu = os.environ.get('CODE_LECTURE') or ''
    if not attendu or not hmac.compare_digest(code.strip().encode(), attendu.encode()):
        time.sleep(1)
        return rendu(request, 'acces.html', erreur='Code incorrect.')
    rep = RedirectResponse('/', status_code=303)
    rep.set_cookie('lecture', _signer('ok'), max_age=DUREE_SESSION * 3, httponly=True, samesite='lax',
                   secure=request.url.scheme == 'https')
    return rep


# ---------- exports et divers ----------
@app.get('/export.csv')
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    entetes = ['date_publication', 'date_tournage', 'categorie', 'titre', 'pays', 'lieu', 'produit', 'statut',
               *CHAMPS_SCRIPT, 'notes', 'lien']
    w.writerow(entetes)
    for v in _toutes():
        w.writerow([v[k] if v[k] is not None else '' for k in entetes])
    return Response('﻿' + buf.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="calendrier_contenus.csv"'})


@app.get('/robots.txt', response_class=PlainTextResponse)
def robots():
    return 'User-agent: *\nDisallow: /\n'


@app.get('/sante')
def sante():
    with moteur().connect() as cx:
        n = cx.execute(select(func.count()).select_from(videos)).scalar()
    return {'ok': True, 'videos': n}
