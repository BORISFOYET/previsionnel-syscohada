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

from .db import (CATEGORIES, CHAMPS_SCRIPT, FORMATS, HASHTAGS, HEURES, PRODUITS, RESEAUX, STATUTS, STATUTS_PUB,
                 comptes, date_tournage_par_defaut, moteur, publications, publications_pour_video, releves, videos)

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
                       LISTE_STATUTS=STATUTS, LISTE_CATEGORIES=CATEGORIES, LISTE_PRODUITS=PRODUITS,
                       RESEAUX=dict(RESEAUX), LISTE_RESEAUX=RESEAUX, FORMATS=dict(FORMATS), LISTE_FORMATS=FORMATS,
                       STATUTS_PUB=dict(STATUTS_PUB), LISTE_STATUTS_PUB=STATUTS_PUB, JOURS=JOURS)


def nombre(n):
    if n is None:
        return '—'
    return f"{n:,}".replace(',', '\u202f')


tpl.env.filters['nombre'] = nombre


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
    with moteur().connect() as cx:
        diffusion = [dict(r._mapping) for r in cx.execute(
            select(publications).where(publications.c.video_id == vid).order_by(publications.c.id))]
    return rendu(request, 'video.html', v=v, prec=tout[i - 1] if i > 0 else None,
                 suiv=tout[i + 1] if i + 1 < len(tout) else None, diffusion=diffusion)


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
        pubs = publications_pour_video({**val, 'id': vid})
        cx.execute(publications.insert(), [{**p, 'maj_par': nom} for p in pubs])
    return RedirectResponse(f'/video/{vid}?ok=1', status_code=303)


@app.post('/video/{vid}/supprimer')
def supprimer(request: Request, vid: int, confirmation: str = Form('')):
    exiger_editeur(request)
    if confirmation != 'SUPPRIMER':
        return RedirectResponse(f'/video/{vid}/modifier?erreur=confirmation', status_code=303)
    with moteur().begin() as cx:
        cx.execute(publications.delete().where(publications.c.video_id == vid))
        cx.execute(videos.delete().where(videos.c.id == vid))
    return RedirectResponse('/?supprime=1', status_code=303)


# ---------- réseaux sociaux ----------
def _pubs(debut=None, fin=None, reseau=''):
    q = select(publications).order_by(publications.c.date_publication, publications.c.heure, publications.c.id)
    if debut:
        q = q.where(publications.c.date_publication >= debut)
    if fin:
        q = q.where(publications.c.date_publication <= fin)
    if reseau:
        q = q.where(publications.c.reseau == reseau)
    with moteur().connect() as cx:
        return [dict(r._mapping) for r in cx.execute(q)]


def _pub(pid):
    with moteur().connect() as cx:
        r = cx.execute(select(publications).where(publications.c.id == pid)).first()
    if not r:
        raise HTTPException(404, 'Publication introuvable')
    return dict(r._mapping)


def _comptes():
    with moteur().connect() as cx:
        return {r.reseau: dict(r._mapping) for r in cx.execute(select(comptes))}


def en_retard(p, aujourdhui=None):
    aujourdhui = aujourdhui or dt.date.today()
    return p['date_publication'] < aujourdhui and p['statut'] not in ('publiee', 'annulee')


tpl.env.globals['en_retard'] = en_retard


@app.get('/reseaux', response_class=HTMLResponse)
def reseaux(request: Request, semaine: str = '', reseau: str = ''):
    aujourdhui = dt.date.today()
    try:
        d = dt.date.fromisoformat(semaine) if semaine else aujourdhui
    except ValueError:
        d = aujourdhui
    lundi = d - dt.timedelta(days=d.weekday())
    jours = [lundi + dt.timedelta(days=i) for i in range(7)]
    liste = _pubs(lundi, jours[-1])
    grille = {r: {j: [] for j in jours} for r, _ in RESEAUX}
    for p in liste:
        if p['reseau'] in grille:
            grille[p['reseau']][p['date_publication']].append(p)
    tout = _pubs()
    retard = [p for p in tout if en_retard(p, aujourdhui)]
    compte = {s: sum(1 for p in liste if p['statut'] == s) for s, _ in STATUTS_PUB}
    lignes = [r for r in RESEAUX if not reseau or r[0] == reseau]
    return rendu(request, 'reseaux.html', jours=jours, grille=grille, lignes=lignes, liste=liste, compte=compte,
                 retard=retard, lundi=lundi, prec=lundi - dt.timedelta(days=7), suiv=lundi + dt.timedelta(days=7),
                 aujourdhui=aujourdhui, reseau=reseau, comptes=_comptes())


@app.get('/reseaux/suivi', response_class=HTMLResponse)
def suivi(request: Request, periode: str = '30'):
    aujourdhui = dt.date.today()
    jours = {'7': 7, '30': 30, '90': 90}.get(periode)
    debut = aujourdhui - dt.timedelta(days=jours) if jours else None
    pubs = [p for p in _pubs(debut, aujourdhui) if p['statut'] == 'publiee']
    cpt = _comptes()
    with moteur().connect() as cx:
        rel = [dict(r._mapping) for r in cx.execute(select(releves).order_by(releves.c.date))]
    stats = []
    for r, lib in RESEAUX:
        ps = [p for p in pubs if p['reseau'] == r]
        vues = sum(p['vues'] or 0 for p in ps)
        inter = sum((p['likes'] or 0) + (p['commentaires'] or 0) + (p['partages'] or 0) for p in ps)
        hist = [x for x in rel if x['reseau'] == r]
        depart = next((x['abonnes'] for x in hist if not debut or x['date'] >= debut), None)
        actuel = (cpt.get(r) or {}).get('abonnes')
        stats.append({'reseau': r, 'lib': lib, 'nb': len(ps), 'vues': vues,
                      'vues_moy': round(vues / len(ps)) if ps else None,
                      'engagement': round(100 * inter / vues, 1) if vues else None,
                      'abonnes': actuel, 'gain': (actuel - depart) if actuel is not None and depart is not None else None,
                      'compte': cpt.get(r) or {}, 'a_saisir': sum(1 for p in ps if p['vues'] is None)})
    top = sorted([p for p in pubs if p['vues']], key=lambda p: p['vues'], reverse=True)[:5]
    tot = {'nb': sum(s['nb'] for s in stats), 'vues': sum(s['vues'] for s in stats),
           'abonnes': sum(s['abonnes'] or 0 for s in stats), 'a_saisir': sum(s['a_saisir'] for s in stats)}
    return rendu(request, 'suivi.html', stats=stats, top=top, tot=tot, periode=periode, aujourdhui=aujourdhui)


@app.post('/reseaux/compte/{reseau}')
def maj_compte(request: Request, reseau: str, abonnes: str = Form(''), identifiant: str = Form(''),
               url: str = Form(''), nom_compte: str = Form('')):
    nom = exiger_editeur(request)
    if reseau not in dict(RESEAUX):
        raise HTTPException(404)
    val = {'identifiant': identifiant.strip()[:120], 'url': url.strip()[:300], 'nom': nom_compte.strip()[:120],
           'maj_par': nom}
    n = _entier(abonnes)
    with moteur().begin() as cx:
        if n is not None:
            val.update(abonnes=n, abonnes_le=dt.date.today())
            cx.execute(releves.insert().values(reseau=reseau, date=dt.date.today(), abonnes=n, maj_par=nom))
        cx.execute(comptes.update().where(comptes.c.reseau == reseau).values(**val))
    return RedirectResponse('/reseaux/suivi?ok=1', status_code=303)


@app.get('/publication/{pid}', response_class=HTMLResponse)
def fiche_pub(request: Request, pid: int):
    p = _pub(pid)
    v = None
    soeurs = []
    if p['video_id']:
        with moteur().connect() as cx:
            r = cx.execute(select(videos).where(videos.c.id == p['video_id'])).first()
            v = dict(r._mapping) if r else None
            soeurs = [dict(x._mapping) for x in cx.execute(
                select(publications).where(publications.c.video_id == p['video_id']).order_by(publications.c.id))]
    return rendu(request, 'publication.html', p=p, v=v, soeurs=soeurs, compte=_comptes().get(p['reseau']) or {})


def _entier(s):
    s = (s or '').replace(' ', '').replace('\u202f', '').replace('.', '').strip()
    try:
        return max(0, int(s)) if s else None
    except ValueError:
        return None


def _valeurs_pub(form):
    s = (form.get('date_publication') or '').strip()
    if not s:
        raise HTTPException(400, 'Date de publication obligatoire')
    heure = (form.get('heure') or '').strip()[:5]
    vid = _entier(form.get('video_id'))
    return {'reseau': form.get('reseau') if form.get('reseau') in dict(RESEAUX) else 'tiktok',
            'format': form.get('format') if form.get('format') in dict(FORMATS) else 'short',
            'date_publication': dt.date.fromisoformat(s), 'heure': heure, 'video_id': vid or None,
            'titre': (form.get('titre') or '').strip()[:200] or 'Sans titre',
            'legende': (form.get('legende') or '').replace('\r\n', '\n').strip(),
            'hashtags': (form.get('hashtags') or '').strip(),
            'statut': form.get('statut') if form.get('statut') in dict(STATUTS_PUB) else 'a_preparer',
            'lien': (form.get('lien') or '').strip()[:300], 'notes': (form.get('notes') or '').strip(),
            **{k: _entier(form.get(k)) for k in ('vues', 'likes', 'commentaires', 'partages', 'abonnes_gagnes')}}


@app.get('/publication/{pid}/modifier', response_class=HTMLResponse)
def modifier_pub_form(request: Request, pid: int):
    exiger_editeur(request)
    return rendu(request, 'publication_form.html', p=_pub(pid), nouveau=False, videos_=_toutes())


@app.post('/publication/{pid}/modifier')
async def modifier_pub(request: Request, pid: int):
    nom = exiger_editeur(request)
    _pub(pid)
    val = _valeurs_pub(await request.form())
    with moteur().begin() as cx:
        cx.execute(publications.update().where(publications.c.id == pid).values(**val, maj_par=nom, maj_le=func.now()))
    return RedirectResponse(f'/publication/{pid}?ok=1', status_code=303)


@app.post('/publication/{pid}/statut')
def statut_pub(request: Request, pid: int, statut: str = Form(...), retour: str = Form('')):
    nom = exiger_editeur(request)
    if statut not in dict(STATUTS_PUB):
        raise HTTPException(400)
    with moteur().begin() as cx:
        cx.execute(publications.update().where(publications.c.id == pid)
                   .values(statut=statut, maj_par=nom, maj_le=func.now()))
    return RedirectResponse(retour if retour.startswith('/') else f'/publication/{pid}', status_code=303)


@app.post('/publication/{pid}/stats')
async def stats_pub(request: Request, pid: int):
    nom = exiger_editeur(request)
    _pub(pid)
    form = await request.form()
    val = {k: _entier(form.get(k)) for k in ('vues', 'likes', 'commentaires', 'partages', 'abonnes_gagnes')}
    lien = (form.get('lien') or '').strip()[:300]
    with moteur().begin() as cx:
        cx.execute(publications.update().where(publications.c.id == pid)
                   .values(**val, lien=lien, maj_par=nom, maj_le=func.now()))
    return RedirectResponse(f'/publication/{pid}?ok=1', status_code=303)


@app.get('/reseaux/ajouter', response_class=HTMLResponse)
def ajouter_pub_form(request: Request, reseau: str = 'linkedin', date: str = ''):
    exiger_editeur(request)
    r = reseau if reseau in dict(RESEAUX) else 'linkedin'
    try:
        d = dt.date.fromisoformat(date) if date else dt.date.today()
    except ValueError:
        d = dt.date.today()
    p = {'reseau': r, 'format': 'texte' if r == 'linkedin' else 'short', 'date_publication': d, 'heure': HEURES[r],
         'video_id': None, 'titre': '', 'legende': '', 'hashtags': HASHTAGS[r], 'statut': 'a_preparer', 'lien': '',
         'notes': '', 'vues': None, 'likes': None, 'commentaires': None, 'partages': None, 'abonnes_gagnes': None}
    return rendu(request, 'publication_form.html', p=p, nouveau=True, videos_=_toutes())


@app.post('/reseaux/ajouter')
async def ajouter_pub(request: Request):
    nom = exiger_editeur(request)
    val = _valeurs_pub(await request.form())
    with moteur().begin() as cx:
        pid = cx.execute(publications.insert().values(**val, maj_par=nom).returning(publications.c.id)).scalar()
    return RedirectResponse(f'/publication/{pid}?ok=1', status_code=303)


@app.post('/publication/{pid}/supprimer')
def supprimer_pub(request: Request, pid: int, confirmation: str = Form('')):
    exiger_editeur(request)
    if confirmation != 'SUPPRIMER':
        return RedirectResponse(f'/publication/{pid}/modifier?erreur=confirmation', status_code=303)
    with moteur().begin() as cx:
        cx.execute(publications.delete().where(publications.c.id == pid))
    return RedirectResponse('/reseaux?supprime=1', status_code=303)


@app.get('/reseaux/export.csv')
def export_pubs():
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    entetes = ['date_publication', 'heure', 'reseau', 'format', 'titre', 'statut', 'legende', 'hashtags', 'lien', 'vues',
               'likes', 'commentaires', 'partages', 'abonnes_gagnes', 'notes']
    w.writerow(entetes)
    for p in _pubs():
        w.writerow([p[k] if p[k] is not None else '' for k in entetes])
    return Response('\ufeff' + buf.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="publications_reseaux.csv"'})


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
