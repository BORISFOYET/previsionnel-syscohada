"""Kit de gestion TPE Account's : devis, factures, caisse, stocks, livres de recettes et de dépenses SYSCOHADA."""
import base64
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import atelier, auth, db, droits, exports, licences, metier, notifs, pilotage
from .metier import (CANAUX, CATEGORIES_DEPENSES, CATEGORIES_RECETTES, MODES, MODES_ENC, PAYS, PERSO, STATUTS_COMMANDE,
                     ErreurMetier, entier)
from .pdf import document_pdf, montant, recu_pdf, unites

ICI = Path(__file__).resolve().parent
BOUTIQUE = os.environ.get('URL_BOUTIQUE', 'https://chariow.com')
NOM = os.environ.get('NOM_PRODUIT', "Kit Gestion TPE")
CONTACT = os.environ.get('CONTACT_SUPPORT', '').strip()
FORMES = ['', 'EI', 'SARL', 'SARLU', 'SA', 'SAS', 'SASU', 'SNC', 'GIE', 'Coopérative']
LIBRE = {'/', '/connexion', '/deconnexion', '/activer', '/renouveler', '/manifest.webmanifest', '/sw.js'}

app = FastAPI(title=NOM, docs_url=None, redoc_url=None, openapi_url=None)
app.mount('/static', StaticFiles(directory=ICI / 'static'), name='static')
tpl = Jinja2Templates(directory=ICI / 'templates')
tpl.env.filters['m'] = lambda v: montant(v or 0)
tpl.env.filters['q'] = lambda v: f'{(v or 0):.10g}'.replace('.', ',')
tpl.env.filters['un'] = unites
tpl.env.filters['d'] = lambda v: v.strftime('%d/%m/%Y') if v else ''
def _court(v):
    v = v or 0
    if abs(v) >= 1_000_000:
        return f'{v / 1_000_000:.1f} M'.replace('.0 M', ' M').replace('.', ',')
    if abs(v) >= 1000:
        return f'{v / 1000:.0f} k'
    return f'{v:.0f}'


tpl.env.filters['court'] = _court
tpl.env.filters['pct'] = lambda v: f'{(v or 0) * 100:g} %'.replace('.', ',')
tpl.env.filters['reste'] = metier.reste_du
tpl.env.globals.update(MODES=MODES, MODES_ENC=MODES_ENC, PERSO=PERSO, CANAUX=CANAUX, STATUTS_COMMANDE=STATUTS_COMMANDE, NATURES=metier.NATURES, TYPES_MVT=metier.TYPES_MVT,
                       code_article=atelier.code_article, prix_courant=metier.prix_courant, NOM=NOM, BOUTIQUE=BOUTIQUE, OFFRES=licences.NOMS, lien_achat=licences.lien, max_offre=licences.max_employes, arrondi=metier.arrondi)


class Redirection(Exception):
    def __init__(self, url):
        self.url = url


@app.exception_handler(Redirection)
async def _redir(request, exc):
    return RedirectResponse(exc.url, 303)


def aller(url, ok='', erreur=''):
    sep = '&' if '?' in url else '?'
    if ok:
        url += f'{sep}ok={quote(ok)}'
    elif erreur:
        url += f'{sep}erreur={quote(erreur)}'
    return RedirectResponse(url, 303)


def contexte(request, gerant=False):
    """Retourne (utilisateur, société) de la session, ou redirige vers la connexion."""
    s = auth.lire(request.cookies.get(auth.COOKIE))
    if not s:
        raise Redirection('/')
    with db.moteur().connect() as cx:
        u = cx.execute(select(db.utilisateurs).where(db.utilisateurs.c.id == s['u'],
                                                     db.utilisateurs.c.societe_id == s['s'])).mappings().first()
        soc = cx.execute(select(db.societes).where(db.societes.c.id == s['s'])).mappings().first()
    if not u or not u['actif'] or not soc:
        raise Redirection('/deconnexion')
    u, soc = dict(u), dict(soc)
    soc['offre_du_jour'] = licences.offre_active(soc)
    soc['max_employes'] = licences.max_employes(soc['offre_du_jour'])
    if u['role'] == 'employe':
        with db.moteur().connect() as cx:
            if u['id'] not in _employes_admis(cx, soc):
                raise Redirection('/deconnexion?motif=offre')
    u.update(droits=droits.de(u), accueil=droits.accueil(u, soc))
    if gerant and u['role'] != 'gerant':
        raise Redirection(u['accueil'] + '?erreur=' + quote('Réservé au gérant.'))
    if not droits.autorise(u, request.method, request.url.path):
        raise Redirection(u['accueil'] + '?erreur=' + quote(f'Votre fonction ({droits.libelle(u)}) ne donne pas accès à cette page.'))
    soc['expire'] = soc['expire_le'] < date.today()
    soc['jours_restants'] = (soc['expire_le'] - date.today()).days
    soc['devise_lib'] = PAYS.get(soc['pays'], {}).get('devise_libelle', soc['devise'])
    if soc['expire'] and request.method == 'POST' and request.url.path not in LIBRE:
        raise Redirection('/renouveler?erreur=' + quote('Abonnement expiré : votre espace est en lecture seule.'))
    return u, soc


def _employes_admis(cx, soc):
    """Employés actifs couverts par l'offre, du plus ancien au plus récent."""
    return cx.execute(select(db.utilisateurs.c.id).where(
        db.utilisateurs.c.societe_id == soc['id'], db.utilisateurs.c.role == 'employe', db.utilisateurs.c.actif.is_(True))
        .order_by(db.utilisateurs.c.id).limit(soc['max_employes'])).scalars().all()


def _place_libre(cx, soc):
    nb = cx.execute(select(func.count()).where(db.utilisateurs.c.societe_id == soc['id'], db.utilisateurs.c.role == 'employe',
                                               db.utilisateurs.c.actif.is_(True))).scalar()
    return nb < soc['max_employes']


def _json(x):
    """JSON sûr dans une balise <script>."""
    return json.dumps(x, ensure_ascii=False).replace('<', '\\u003c')


def _badges(sid, uid=None, avec_atelier=False):
    with db.moteur().connect() as cx:
        impayes = cx.execute(select(func.count()).where(
            db.documents.c.societe_id == sid, db.documents.c.type == 'facture', db.documents.c.statut == 'valide',
            metier.RESTE > 0)).scalar()
        retards = cx.execute(select(func.count()).where(
            db.documents.c.societe_id == sid, db.documents.c.type == 'commande',
            db.documents.c.statut.in_(metier.COMMANDE_OUVERTE), db.documents.c.echeance < date.today())).scalar()
        q = select(func.count()).where(db.demandes.c.societe_id == sid, db.demandes.c.statut == 'attente')
        demandes = cx.execute(q.where(db.demandes.c.utilisateur_id == uid) if uid else q).scalar()
        alertes = cx.execute(select(func.count()).where(
            db.articles.c.societe_id == sid, metier.EN_ALERTE)).scalar()
        plus = atelier.a_suivre(cx, sid) if avec_atelier else {}
    return {'impayes': impayes, 'alertes': alertes, 'retards': retards, 'demandes': demandes, **plus}


def page(request, nom, u=None, soc=None, **kw):
    if soc:
        kw['nav_badges'] = _badges(soc['id'], None if u['role'] == 'gerant' else u['id'], soc['atelier'])
    kw.update(u=u, soc=soc, ok=request.query_params.get('ok', ''), erreur=kw.get('erreur') or request.query_params.get('erreur', ''),
              chemin=request.url.path, aujourdhui=date.today())
    return tpl.TemplateResponse(request, nom, kw, status_code=kw.pop('code_http', 200))


def tx():
    return db.moteur().begin()


def _notifier(soc, u, pref, titre, texte, url='/tableau'):
    """Notification push aux gérants (après l'enregistrement : un échec d'envoi ne bloque rien)."""
    notifs.signaler(soc['id'], u['id'], pref, titre, f'{texte} · par {u["nom"]}', url)


def _date(v, defaut=None):
    try:
        return date.fromisoformat(v) if v else defaut
    except ValueError:
        return defaut


def _mois(v):
    try:
        datetime.strptime(v, '%Y-%m')
        return v
    except (TypeError, ValueError):
        return date.today().strftime('%Y-%m')


# ------------------------------------------------------------------ PWA
@app.get('/sante')
def sante():
    """Vérifie que la base répond (supervision et contrôle après déploiement)."""
    try:
        with db.moteur().connect() as cx:
            cx.execute(select(func.count()).select_from(db.societes)).scalar()
        return {'statut': 'ok'}
    except Exception as e:  # noqa: BLE001
        return Response(json.dumps({'statut': 'erreur', 'detail': type(e).__name__ + ': ' + str(e).split('\n')[0][:200]}),
                        status_code=503, media_type='application/json')


@app.get('/manifest.webmanifest')
def manifest():
    return Response(json.dumps({
        'id': '/', 'name': NOM + " · Account's", 'short_name': 'Gestion TPE', 'lang': 'fr', 'dir': 'ltr',
        'description': 'Ventes, caisse, stocks, factures et livres SYSCOHADA de votre entreprise, sur téléphone et ordinateur.',
        'start_url': '/tableau', 'scope': '/', 'display': 'standalone', 'orientation': 'any',
        'background_color': '#F7F5FC', 'theme_color': '#331C77', 'categories': ['business', 'finance', 'productivity'],
        'icons': [{'src': '/static/icone-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
                  {'src': '/static/icone-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
                  {'src': '/static/icone-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'}],
        'screenshots': [{'src': '/static/capture-mobile.jpg', 'sizes': '780x1580', 'type': 'image/jpeg', 'form_factor': 'narrow',
                         'label': 'Tableau de bord sur téléphone'},
                        {'src': '/static/capture-ordinateur.jpg', 'sizes': '1440x900', 'type': 'image/jpeg', 'form_factor': 'wide',
                         'label': 'Tableau de bord sur ordinateur'}],
        'shortcuts': [{'name': 'Nouvelle vente', 'url': '/vente', 'icons': [{'src': '/static/icone-192.png', 'sizes': '192x192'}]},
                      {'name': 'Caisse', 'url': '/caisse', 'icons': [{'src': '/static/icone-192.png', 'sizes': '192x192'}]}],
    }, ensure_ascii=False), media_type='application/manifest+json')


@app.get('/.well-known/assetlinks.json')
def assetlinks():
    """Lien entre le site et l'application Android (Trusted Web Activity) : sans lui, la barre d'adresse s'affiche."""
    paquet = os.environ.get('ANDROID_PACKAGE', '').strip()
    empreintes = [e.strip().upper() for e in os.environ.get('ANDROID_SHA256', '').split(',') if e.strip()]
    liens = [{'relation': ['delegate_permission/common.handle_all_urls'],
              'target': {'namespace': 'android_app', 'package_name': paquet, 'sha256_cert_fingerprints': empreintes}}
             ] if paquet and empreintes else []
    return Response(json.dumps(liens), media_type='application/json')


@app.middleware('http')
async def canal_android(request: Request, call_next):
    """Dans l'application Play Store, pas de lien d'achat externe (règles de paiement Google Play)."""
    nouveau = request.query_params.get('canal') == 'android' or request.headers.get('referer', '').startswith('android-app://')
    request.state.android = nouveau or request.cookies.get('canal') == 'android'
    r = await call_next(request)
    if nouveau and request.cookies.get('canal') != 'android':
        r.set_cookie('canal', 'android', max_age=400 * 86400, httponly=True, samesite='lax', secure=os.environ.get('HTTPS', '1') == '1')
    return r


@app.get('/confidentialite', response_class=HTMLResponse)
def confidentialite(request: Request):
    return page(request, 'confidentialite.html', contact=CONTACT)


@app.get('/suppression-compte', response_class=HTMLResponse)
def suppression_compte(request: Request):
    return page(request, 'suppression.html', contact=CONTACT)


@app.get('/sw.js')
def sw():
    return Response((ICI / 'static' / 'sw.js').read_text(), media_type='application/javascript')


# ------------------------------------------------------------------ accès
@app.get('/', response_class=HTMLResponse)
def accueil(request: Request):
    if auth.lire(request.cookies.get(auth.COOKIE)):
        return RedirectResponse('/tableau', 303)
    return page(request, 'accueil.html', demo=licences.demo())


def _ouvrir_session(u):
    # /tableau renvoie un employé vers sa première page utile
    r = RedirectResponse('/vente' if u['role'] != 'gerant' and 'vendre' in droits.de(u) else '/tableau', 303)
    r.set_cookie(auth.COOKIE, auth.jeton(u['id'], u['societe_id']), httponly=True, samesite='lax',
                 secure=os.environ.get('HTTPS', '1') == '1', max_age=auth.DUREE)
    return r


@app.post('/connexion')
async def connexion(request: Request):
    f = await request.form()
    ident = (f.get('identifiant') or '').strip().lower()
    with tx() as cx:
        u = cx.execute(select(db.utilisateurs).where(db.utilisateurs.c.identifiant == ident)).mappings().first()
        maintenant = datetime.now()
        if u and u['bloque_jusqua'] and u['bloque_jusqua'] > maintenant:
            return page(request, 'accueil.html', demo=licences.demo(), code_http=429,
                        erreur='Trop d’essais. Réessayez dans 15 minutes.')
        if not u or not u['actif'] or not auth.verifier(f.get('secret') or '', u['secret']):
            if u:
                echecs = (u['echecs'] or 0) + 1
                cx.execute(update(db.utilisateurs).where(db.utilisateurs.c.id == u['id']).values(
                    echecs=0 if echecs >= 5 else echecs,
                    bloque_jusqua=maintenant + timedelta(minutes=15) if echecs >= 5 else None))
            return page(request, 'accueil.html', demo=licences.demo(), code_http=401,
                        erreur='Identifiant ou mot de passe incorrect.')
        cx.execute(update(db.utilisateurs).where(db.utilisateurs.c.id == u['id']).values(echecs=0, bloque_jusqua=None))
        metier.tracer(cx, u['societe_id'], u['id'], 'connexion')
    return _ouvrir_session(u)


@app.get('/deconnexion')
def deconnexion(motif: str = ''):
    r = aller('/', erreur='Votre accès est suspendu : l’offre de votre entreprise couvre moins d’employés. Parlez-en à votre gérant.'
              if motif == 'offre' else '')
    r.delete_cookie(auth.COOKIE)
    return r


def _pays_liste():
    return sorted(({'code': k, **v} for k, v in PAYS.items()), key=lambda p: p['nom'])


@app.get('/activer', response_class=HTMLResponse)
def activer_form(request: Request):
    return page(request, 'activer.html', pays=_pays_liste(), formes=FORMES, demo=licences.demo(), f={})


@app.post('/activer')
async def activer(request: Request):
    f = dict(await request.form())
    def refus(msg):
        return page(request, 'activer.html', pays=_pays_liste(), formes=FORMES, demo=licences.demo(), f=f,
                    erreur=msg, code_http=400)
    raison = (f.get('raison_sociale') or '').strip()
    pays = f.get('pays')
    ident = (f.get('identifiant') or '').strip().lower()
    mdp = f.get('mot_de_passe') or ''
    if not raison or pays not in PAYS or not (f.get('nom') or '').strip() or len(ident) < 3:
        return refus('Remplissez tous les champs.')
    if len(mdp) < 8:
        return refus('Le mot de passe doit faire au moins 8 caractères.')
    if mdp != f.get('confirmation'):
        return refus('Les deux mots de passe ne sont pas identiques.')
    try:
        info = licences.verifier_neuve(f.get('cle'))
        if info['nature'] != 'kit':
            raise licences.ErreurLicence('Cette clé sert à un espace déjà créé. Connectez-vous avec votre compte de gérant, '
                                         'puis saisissez-la dans « Renouveler ». Elle n’a pas été utilisée.')
    except licences.ErreurLicence as e:
        return refus(str(e))
    with db.moteur().connect() as cx:
        if cx.execute(select(db.societes.c.id).where(db.societes.c.licence == info['cle'])).first():
            return refus('Cette clé a déjà servi à créer un espace. Connectez-vous avec votre identifiant.')
        if cx.execute(select(db.utilisateurs.c.id).where(db.utilisateurs.c.identifiant == ident)).first():
            return refus('Cet identifiant est déjà pris : choisissez-en un autre.')
    try:
        licences.activer(info['cle'], 'gestion:' + raison.upper()[:150])
    except licences.ErreurLicence as e:
        return refus(str(e))
    p = PAYS[pays]
    try:
        with tx() as cx:
            sid = cx.execute(insert(db.societes).values(
                licence=info['cle'], raison_sociale=raison[:200], pays=pays, devise=p['devise'], offre=info['offre'],
                forme=f.get('forme', '') if f.get('forme') in FORMES else '',
                telephone=(f.get('telephone') or '')[:60], expire_le=licences.echeance(info['expire']))
            ).inserted_primary_key[0]
            uid = cx.execute(insert(db.utilisateurs).values(
                societe_id=sid, nom=f['nom'].strip()[:120], identifiant=ident[:160], secret=auth.hacher(mdp),
                role='gerant')).inserted_primary_key[0]
            metier.tracer(cx, sid, uid, 'espace_cree', f'{raison} ({pays})')
    except IntegrityError:
        return refus('Cette clé ou cet identifiant est déjà utilisé.')
    r = _ouvrir_session({'id': uid, 'societe_id': sid, 'role': 'gerant'})
    r.headers['location'] = '/societe?ok=' + quote('Espace créé. Complétez les informations de votre société.')
    return r


@app.get('/renouveler', response_class=HTMLResponse)
def renouveler_form(request: Request):
    u, soc = contexte(request, gerant=True)
    return page(request, 'renouveler.html', u, soc, confirmer=request.query_params.get('confirmer') == '1')


@app.post('/renouveler')
async def renouveler(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    try:
        info = licences.verifier_neuve(f.get('cle'))
        with db.moteur().connect() as cx:
            if cx.execute(select(db.societes.c.id).where(db.societes.c.licence == info['cle'])).first() or \
                    cx.execute(select(db.renouvellements.c.id).where(db.renouvellements.c.licence == info['cle'])).first():
                raise licences.ErreurLicence('Cette clé a déjà été utilisée.')
        valeurs = licences.prolonger(soc, info, confirme=f.get('confirme') == '1')
        licences.activer(info['cle'], f'gestion-renouvellement:{soc["id"]}')
    except licences.AConfirmer as e:
        return aller('/renouveler?confirmer=1', erreur=str(e))
    except licences.ErreurLicence as e:
        return aller('/renouveler', erreur=str(e))
    nouvelle = valeurs.get('expire_le', soc['expire_le'])
    offre = valeurs['offre']
    if info['nature'] == 'passage':
        bilan = f'Offre Équipe activée : jusqu’à {licences.max_employes("equipe")} employés.'
    else:
        bilan = f'Abonnement prolongé jusqu’au {nouvelle:%d/%m/%Y}.'
        if valeurs['offre_suivante']:
            bilan += f' Offre {licences.NOMS[valeurs["offre_suivante"]]} à partir du {valeurs["offre_suivante_le"]:%d/%m/%Y}.'
        elif offre != soc['offre_du_jour']:
            bilan += f' Offre {licences.NOMS[offre]} : jusqu’à {licences.max_employes(offre)} employés.'
    with tx() as cx:
        cx.execute(insert(db.renouvellements).values(societe_id=soc['id'], licence=info['cle'],
                                                     ancienne_echeance=soc['expire_le'], nouvelle_echeance=nouvelle))
        cx.execute(update(db.societes).where(db.societes.c.id == soc['id']).values(**valeurs))
        metier.tracer(cx, soc['id'], u['id'], 'renouvellement', bilan)
    return aller('/equipe' if info['nature'] == 'passage' else '/tableau', ok=bilan)


# ------------------------------------------------------------------ société et équipe
@app.get('/societe', response_class=HTMLResponse)
def societe_form(request: Request):
    u, soc = contexte(request, gerant=True)
    return page(request, 'societe.html', u, soc, pays=_pays_liste(), formes=FORMES)


@app.post('/societe')
async def societe(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    vals = {k: (f.get(k) or '').strip()[:300] for k in ('raison_sociale', 'adresse', 'telephone', 'email', 'rccm',
                                                       'niu', 'regime')}
    if not vals['raison_sociale']:
        return aller('/societe', erreur='La raison sociale est obligatoire.')
    vals['forme'] = f.get('forme') if f.get('forme') in FORMES else ''
    vals['mentions'] = (f.get('mentions') or '')[:1500]
    vals['assujetti_tva'] = f.get('assujetti_tva') == '1'
    for k in ('couleur1', 'couleur2'):
        c = f.get(k) or ''
        if len(c) == 7 and c.startswith('#'):
            vals[k] = c
    if f.get('pays') in PAYS:
        vals['pays'], vals['devise'] = f['pays'], PAYS[f['pays']]['devise']
    logo = f.get('logo')
    if logo is not None and getattr(logo, 'filename', ''):
        contenu = await logo.read()
        if len(contenu) > 300_000:
            return aller('/societe', erreur='Logo trop lourd (300 Ko maximum).')
        typ = 'image/png' if contenu[:4] == b'\x89PNG' else 'image/jpeg' if contenu[:2] == b'\xff\xd8' else None
        if not typ:
            return aller('/societe', erreur='Logo : format PNG ou JPEG uniquement.')
        vals['logo'] = f'data:{typ};base64,' + base64.b64encode(contenu).decode()
    if f.get('retirer_logo') == '1':
        vals['logo'] = ''
    with tx() as cx:
        cx.execute(update(db.societes).where(db.societes.c.id == soc['id']).values(**vals))
        metier.tracer(cx, soc['id'], u['id'], 'societe_modifiee')
    return aller('/societe', ok='Informations enregistrées.')


@app.post('/societe/regles')
async def societe_regles(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    vals = {'remise_max_employe': min(max(metier._nombre(f.get('remise_max_employe')), 0), 100),
            'seuil_justificatif': max(entier(f.get('seuil_justificatif')), 0),
            'seuil_validation': max(entier(f.get('seuil_validation')), 0)}
    with tx() as cx:
        cx.execute(update(db.societes).where(db.societes.c.id == soc['id']).values(**vals))
        metier.tracer(cx, soc['id'], u['id'], 'regles_modifiees',
                      f'remise {vals["remise_max_employe"]:g} %, reçu {vals["seuil_justificatif"]}, validation {vals["seuil_validation"]}')
    return aller('/societe', ok='Règles de contrôle enregistrées.')


@app.post('/societe/atelier')
async def societe_atelier(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    oui = f.get('atelier') == '1'
    with tx() as cx:
        atelier.activer(cx, soc['id'], u['id'], oui, f.get('reception_separee') == '1' if oui else bool(soc['reception_separee']),
                        f.get('cout_horaire') if oui else soc['cout_horaire'] or 0)
    return aller('/societe', ok='Option Atelier enregistrée : retrouvez Achats, Fabrication et Lieux dans le menu.' if oui
                 else 'Option Atelier désactivée. Vos données sont conservées.')


@app.post('/societe/supprimer')
async def societe_supprimer(request: Request):
    """Suppression définitive de l'espace et de toutes ses données (exigence Google Play)."""
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    if (f.get('confirmation') or '').strip().upper() != soc['raison_sociale'].strip().upper():
        return aller('/societe', erreur='Pour supprimer, recopiez exactement le nom de la société.')
    with tx() as cx:
        stocke = cx.execute(select(db.utilisateurs.c.secret).where(db.utilisateurs.c.id == u['id'])).scalar()
        if not auth.verifier(f.get('mot_de_passe') or '', stocke):
            return aller('/societe', erreur='Mot de passe incorrect : rien n’a été supprimé.')
        docs = select(db.documents.c.id).where(db.documents.c.societe_id == soc['id'])
        cx.execute(db.lignes.delete().where(db.lignes.c.document_id.in_(docs)))
        for t in reversed(db.meta.sorted_tables):
            if t.name != 'societes' and 'societe_id' in t.c:
                cx.execute(t.delete().where(t.c.societe_id == soc['id']))
        cx.execute(db.societes.delete().where(db.societes.c.id == soc['id']))
    r = aller('/', ok='Votre espace et toutes ses données ont été supprimés définitivement.')
    r.delete_cookie(auth.COOKIE)
    return r


PLEIN = 'Nombre maximum d’employés atteint pour votre offre.'


@app.get('/equipe', response_class=HTMLResponse)
def equipe(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        membres = cx.execute(select(db.utilisateurs).where(db.utilisateurs.c.societe_id == soc['id'])
                             .order_by(db.utilisateurs.c.role.desc(), db.utilisateurs.c.nom)).mappings().all()
        admis = _employes_admis(cx, soc)
    actifs = sum(m['role'] == 'employe' and m['actif'] for m in membres)
    return page(request, 'equipe.html', u, soc, membres=membres, admis=admis, actifs=actifs,
                fonctions=_fonctions(soc), libelle_fonction=droits.libelle)


def _fonctions(soc):
    return {k: v for k, v in droits.FONCTIONS.items() if soc['atelier'] or k not in droits.RESERVEES_ATELIER}


@app.post('/equipe')
async def equipe_ajout(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    nom, ident, pin = (f.get('nom') or '').strip(), (f.get('identifiant') or '').strip().lower(), f.get('pin') or ''
    if not nom or len(ident) < 3:
        return aller('/equipe', erreur='Nom et identifiant (3 caractères minimum) obligatoires.')
    fonction = f.get('fonction') or ''
    if fonction not in _fonctions(soc):
        return aller('/equipe', erreur='Choisissez une fonction de la liste.')
    if not (pin.isdigit() and 4 <= len(pin) <= 8):
        return aller('/equipe', erreur='Le code PIN doit contenir 4 à 8 chiffres.')
    with tx() as cx:
        if not _place_libre(cx, soc):
            return aller('/equipe', erreur=PLEIN)
        if cx.execute(select(db.utilisateurs.c.id).where(db.utilisateurs.c.identifiant == ident)).first():
            return aller('/equipe', erreur='Cet identifiant est déjà pris.')
        cx.execute(insert(db.utilisateurs).values(societe_id=soc['id'], nom=nom[:120], identifiant=ident[:160],
                                                  secret=auth.hacher(pin), role='employe', fonction=fonction))
        metier.tracer(cx, soc['id'], u['id'], 'employe_ajoute', f'{nom} · {droits.FONCTIONS[fonction][0]}')
    return aller('/equipe', ok=f'{nom} peut se connecter avec l’identifiant « {ident} » et son code PIN.')


@app.post('/equipe/{mid}/actif')
async def equipe_actif(request: Request, mid: int):
    u, soc = contexte(request, gerant=True)
    with tx() as cx:
        m = cx.execute(select(db.utilisateurs).where(db.utilisateurs.c.id == mid, db.utilisateurs.c.societe_id == soc['id'],
                                                     db.utilisateurs.c.role == 'employe')).mappings().first()
        if not m:
            return aller('/equipe', erreur='Employé introuvable.')
        if not m['actif'] and not _place_libre(cx, soc):
            return aller('/equipe', erreur=PLEIN)
        cx.execute(update(db.utilisateurs).where(db.utilisateurs.c.id == mid).values(actif=not m['actif']))
        metier.tracer(cx, soc['id'], u['id'], 'employe_' + ('desactive' if m['actif'] else 'reactive'), m['nom'])
    return aller('/equipe', ok='Modification enregistrée.')


@app.post('/equipe/{mid}/fonction')
async def equipe_fonction(request: Request, mid: int):
    u, soc = contexte(request, gerant=True)
    fonction = (await request.form()).get('fonction') or ''
    if fonction not in _fonctions(soc):
        return aller('/equipe', erreur='Choisissez une fonction de la liste.')
    with tx() as cx:
        m = cx.execute(select(db.utilisateurs).where(db.utilisateurs.c.id == mid, db.utilisateurs.c.societe_id == soc['id'],
                                                     db.utilisateurs.c.role == 'employe')).mappings().first()
        if not m:
            return aller('/equipe', erreur='Employé introuvable.')
        cx.execute(update(db.utilisateurs).where(db.utilisateurs.c.id == mid).values(fonction=fonction))
        metier.tracer(cx, soc['id'], u['id'], 'employe_fonction', f'{m["nom"]} : {droits.FONCTIONS[fonction][0]}')
    return aller('/equipe', ok=f'{m["nom"]} : {droits.FONCTIONS[fonction][0].lower()}. Le changement s’applique tout de suite.')


@app.post('/motdepasse')
async def mot_de_passe(request: Request):
    u, soc = contexte(request)
    f = await request.form()
    with tx() as cx:
        stocke = cx.execute(select(db.utilisateurs.c.secret).where(db.utilisateurs.c.id == u['id'])).scalar()
        if not auth.verifier(f.get('actuel') or '', stocke):
            return aller('/equipe' if u['role'] == 'gerant' else u['accueil'], erreur='Mot de passe actuel incorrect.')
        nouveau = f.get('nouveau') or ''
        if (u['role'] == 'gerant' and len(nouveau) < 8) or (u['role'] == 'employe' and not (nouveau.isdigit() and 4 <= len(nouveau) <= 8)):
            return aller('/equipe' if u['role'] == 'gerant' else u['accueil'],
                         erreur='Nouveau secret trop court (8 caractères pour le gérant, PIN de 4 à 8 chiffres).')
        cx.execute(update(db.utilisateurs).where(db.utilisateurs.c.id == u['id']).values(secret=auth.hacher(nouveau)))
        metier.tracer(cx, soc['id'], u['id'], 'secret_modifie')
    return aller('/equipe' if u['role'] == 'gerant' else u['accueil'], ok='Mot de passe modifié.')


# ------------------------------------------------------------------ clients et articles
@app.get('/clients', response_class=HTMLResponse)
def clients_liste(request: Request):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        rows = cx.execute(select(db.clients).where(db.clients.c.societe_id == soc['id'], db.clients.c.actif.is_(True))
                          .order_by(db.clients.c.nom)).mappings().all()
        dus = dict(cx.execute(select(db.documents.c.client_id, func.sum(metier.RESTE))
                              .where(db.documents.c.societe_id == soc['id'], db.documents.c.type == 'facture',
                                     db.documents.c.statut == 'valide').group_by(db.documents.c.client_id)).all())
    return page(request, 'clients.html', u, soc, clients=rows, dus=dus)


@app.post('/clients')
async def clients_enreg(request: Request):
    u, soc = contexte(request)
    f = await request.form()
    vals = {k: (f.get(k) or '').strip()[:300] for k in ('nom', 'telephone', 'email', 'adresse', 'niu')}
    if not vals['nom']:
        return aller('/clients', erreur='Le nom du client est obligatoire.')
    cid = entier(f.get('id'))
    with tx() as cx:
        if cid:
            if u['role'] != 'gerant':
                return aller('/clients', erreur='Réservé au gérant.')
            cx.execute(update(db.clients).where(db.clients.c.id == cid, db.clients.c.societe_id == soc['id']).values(**vals))
        else:
            cid = cx.execute(insert(db.clients).values(societe_id=soc['id'], **vals)).inserted_primary_key[0]
        metier.tracer(cx, soc['id'], u['id'], 'client_enregistre', vals['nom'])
    retour = f.get('retour') or '/clients'
    return aller(retour if retour.startswith('/') else '/clients', ok=f'Client « {vals["nom"]} » enregistré.')


@app.get('/articles', response_class=HTMLResponse)
def articles_liste(request: Request):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        rows = cx.execute(select(db.articles).where(db.articles.c.societe_id == soc['id'], db.articles.c.actif.is_(True))
                          .order_by(db.articles.c.nom)).mappings().all()
    return page(request, 'articles.html', u, soc, articles=rows, tva_pays=PAYS[soc['pays']]['tva'])


@app.post('/articles')
async def articles_enreg(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    nom = (f.get('nom') or '').strip()
    if not nom:
        return aller('/articles', erreur='Le nom de l’article est obligatoire.')
    tva = metier._nombre(f.get('tva'), PAYS[soc['pays']]['tva'] * 100) / 100
    if not soc['assujetti_tva']:
        tva = 0
    vals = dict(nom=nom[:200], reference=(f.get('reference') or '')[:60], unite=(f.get('unite') or 'unité')[:30],
                type='service' if f.get('type') == 'service' else 'produit', prix_vente=max(entier(f.get('prix_vente')), 0),
                tva=min(max(tva, 0), 1), seuil_alerte=max(metier._nombre(f.get('seuil_alerte')), 0))
    if 'collection' in f:
        vals['collection'] = f['collection'].strip()[:60]
    aid = entier(f.get('id'))
    if soc['atelier'] and 'nature' in f:
        unite_achat, coef = (f.get('unite_achat') or '').strip()[:30], metier._nombre(f.get('coef_achat'), 1)
        if unite_achat and coef <= 0:
            return aller(f'/articles/{aid}' if aid else '/articles', erreur='Indiquez combien d’unités de stock contient une unité d’achat.')
        vals.update(nature=f.get('nature') if f.get('nature') in metier.NATURES else 'marchandise', unite_achat=unite_achat,
                    coef_achat=coef if unite_achat else 1, seuil_max=max(metier._nombre(f.get('seuil_max')), 0),
                    code=(f.get('code') or '').strip()[:40])
        with db.moteur().connect() as cx:
            if vals['code'] and cx.execute(select(db.articles.c.id).where(
                    db.articles.c.societe_id == soc['id'], db.articles.c.actif.is_(True), db.articles.c.code == vals['code'],
                    db.articles.c.id != aid)).first():
                return aller(f'/articles/{aid}' if aid else '/articles', erreur='Ce code est déjà utilisé par un autre article.')
    with tx() as cx:
        if aid:
            cx.execute(update(db.articles).where(db.articles.c.id == aid, db.articles.c.societe_id == soc['id']).values(**vals))
            metier.tracer(cx, soc['id'], u['id'], 'article_modifie', f'{nom} prix {vals["prix_vente"]}')
            if soc['atelier'] and f.get('propager') == '1':
                cx.execute(update(db.articles).where(db.articles.c.societe_id == soc['id'], db.articles.c.modele_id == aid).values(
                    prix_vente=vals['prix_vente'], tva=vals['tva']))
        else:
            aid = cx.execute(insert(db.articles).values(societe_id=soc['id'], **vals)).inserted_primary_key[0]
            q = metier._nombre(f.get('stock_initial'))
            if q > 0 and vals['type'] == 'produit':
                metier.entree_stock(cx, soc['id'], u['id'], aid, q, metier._nombre(f.get('prix_achat')), 'Stock d’ouverture')
            metier.tracer(cx, soc['id'], u['id'], 'article_cree', nom)
    return aller(f'/articles/{aid}' if soc['atelier'] and f.get('id') else '/articles', ok=f'Article « {nom} » enregistré.')


@app.post('/articles/{aid}/archiver')
async def articles_archiver(request: Request, aid: int):
    u, soc = contexte(request, gerant=True)
    with tx() as cx:
        cx.execute(update(db.articles).where(db.articles.c.id == aid, db.articles.c.societe_id == soc['id']).values(actif=False))
        metier.tracer(cx, soc['id'], u['id'], 'article_archive', f'#{aid}')
    return aller('/articles', ok='Article retiré du catalogue.')


def _catalogue(cx, sid, vente=False):
    """Articles actifs. vente=True : seulement ce qui se vend, au prix du jour (solde comprise)."""
    q = select(db.articles).where(db.articles.c.societe_id == sid, db.articles.c.actif.is_(True)).order_by(db.articles.c.nom)
    if vente:
        q = q.where((db.articles.c.type == 'service') | db.articles.c.nature.in_(metier.NATURES_VENTE), db.articles.c.est_modele.is_not(True))
    return [{**a, 'prix_normal': a['prix_vente'], 'prix_vente': metier.prix_courant(a)} if vente else dict(a) for a in cx.execute(q).mappings()]


def _clients(cx, sid):
    return cx.execute(select(db.clients.c.id, db.clients.c.nom).where(db.clients.c.societe_id == sid,
                                                                    db.clients.c.actif.is_(True))
                      .order_by(db.clients.c.nom)).mappings().all()


def _lignes_formulaire(f):
    g = f.getlist
    n = max(len(g('q')), len(g('des')))
    def at(k, i):
        v = g(k)
        return v[i] if i < len(v) else ''
    return [{'article_id': entier(at('art', i)) or None, 'designation': at('des', i), 'quantite': at('q', i),
             'prix': at('pu', i), 'remise': at('rem', i), 'tva': metier._nombre(at('tva', i)) / 100} for i in range(n)]


def _tva(soc):
    return PAYS[soc['pays']]['tva'] if soc['assujetti_tva'] else 0


def _livreurs(cx, sid):
    """Noms déjà utilisés, proposés à la saisie pour éviter les doublons d'orthographe."""
    noms = cx.execute(select(db.documents.c.livreur).where(db.documents.c.societe_id == sid, db.documents.c.livreur != '')
                      .distinct()).scalars().all()
    return sorted(set(noms))


# ------------------------------------------------------------------ vente au comptoir
@app.get('/vente', response_class=HTMLResponse)
def vente_form(request: Request):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        cat = _catalogue(cx, soc['id'], vente=True)
        lieux = atelier.lieux_de_vente(cx, soc['id']) if soc['atelier'] else []
        ailleurs = atelier.stocks_par_lieu(cx, soc['id']) if soc['atelier'] else {}
        modeles = {m.id: m.nom for m in cx.execute(select(db.articles.c.id, db.articles.c.nom).where(
            db.articles.c.id.in_({a['modele_id'] for a in cat if a['modele_id']})))}
        for a in cat:
            par = ailleurs.get(a['id'], {})
            a['stocks'] = {str(l['id']): round(a['stock'] - sum(par.values()), 6) if l['principal'] else par.get(l['id'], 0) for l in lieux}
            if lieux:
                a['stock'] = a['stocks'][str(lieux[0]['id'])]
        q = (select(db.documents).where(db.documents.c.societe_id == soc['id'], db.documents.c.type == 'facture',
                                        db.documents.c.comptoir.is_(True), db.documents.c.date == date.today())
             .order_by(db.documents.c.id.desc()))
        if u['role'] != 'gerant':
            q = q.where(db.documents.c.cree_par == u['id'])
        ventes = cx.execute(q).mappings().all()
        recus = dict(cx.execute(select(db.tresorerie.c.document_id, func.max(db.tresorerie.c.id)).where(
            db.tresorerie.c.document_id.in_([v['id'] for v in ventes]), db.tresorerie.c.recu.isnot(None),
            db.tresorerie.c.annule.is_(False)).group_by(db.tresorerie.c.document_id)).all()) if ventes else {}
        livreurs = _livreurs(cx, soc['id'])
    return page(request, 'vente.html', u, soc, recus=recus, livreurs=livreurs, tva_livraison=_tva(soc), catalogue=cat, lieux=lieux, modeles=modeles,
                catalogue_json=_json([{'id': a['id'], 'nom': a['nom'], 'prix': a['prix_vente'], 'tva': a['tva'], 'stock': a['stock'],
                                       'stocks': a['stocks'], 'type': a['type'], 'unite': a['unite'], 'code': atelier.code_article(a),
                                       'seuil': a['seuil_alerte']} for a in cat]), ventes=ventes)


@app.post('/vente')
async def vente(request: Request):
    u, soc = contexte(request)
    f = await request.form()
    mode = f.get('mode') if f.get('mode') in MODES_ENC else 'especes'
    canal, livreur = f.get('canal') or 'boutique', (f.get('livreur') or '').strip()[:120]
    remise, motif = min(max(metier._nombre(f.get('remise')), 0), 100), (f.get('motif') or '').strip()[:200]
    note = f'Remise {remise:g} % : {motif or "sans motif"}' if remise else ''
    fid = did = None
    try:
        if remise and not motif and u['role'] != 'gerant':
            raise ErreurMetier('Indiquez le motif de la remise.')
        with tx() as cx:
            brutes = [{'article_id': entier(a), 'quantite': q, 'remise': remise} for a, q in zip(f.getlist('art'), f.getlist('q'))]
            lgs = (metier.preparer_lignes(cx, soc['id'], brutes, prix_libre=False, remise_max=100)
                   + metier.ligne_livraison(f.get('livraison'), _tva(soc)))
            total = metier.totaux(lgs)['ttc']
            if u['role'] != 'gerant' and remise > (soc['remise_max_employe'] or 0) + 1e-9:
                articles_txt = ', '.join(f'{l["quantite"]:g} {l["designation"]}' for l in lgs if l['nature'] != 'livraison')
                titre = f'Remise de {remise:g} % sur {montant(total, soc["devise_lib"])}'
                did = metier.creer_demande(cx, soc['id'], u['id'], 'remise', titre, f'{motif} · {articles_txt}', total,
                                           {'lignes': lgs, 'mode': mode, 'canal': canal, 'livreur': livreur, 'note': note,
                                            'lieu_id': entier(f.get('lieu_id')) or None})
            else:
                fid = metier.vente_comptoir(cx, soc['id'], u['id'], lgs, mode, canal=canal, livreur=livreur, note=note,
                                            lieu_id=entier(f.get('lieu_id')) or None)
                doc, _ = metier.document(cx, soc['id'], fid)
    except ErreurMetier as e:
        return aller('/vente', erreur=str(e))
    if did:
        _notifier(soc, u, 'demandes', f'À valider : {titre}', motif[:80], '/demandes')
        return aller('/demandes', ok='Remise au-dessus de votre plafond : la vente sera enregistrée dès que le gérant l’accepte.')
    _notifier(soc, u, 'ventes', f'Vente : {montant(doc["total_ttc"], soc["devise_lib"])}',
              f'{doc["numero"]} · {MODES_ENC[mode]}' + (f' · remise {remise:g} %' if remise else ''), f'/documents/{fid}')
    return aller('/vente', ok=f'Vente {doc["numero"]} enregistrée : {montant(doc["total_ttc"], soc["devise_lib"])}.')


# ------------------------------------------------------------------ devis, factures, avoirs
TYPES = {'devis': 'Devis', 'commande': 'Commandes', 'facture': 'Factures', 'avoir': 'Avoirs'}


@app.get('/documents', response_class=HTMLResponse)
def documents_liste(request: Request, type: str = 'facture', statut: str = ''):
    u, soc = contexte(request)
    type = type if type in TYPES else 'facture'
    with db.moteur().connect() as cx:
        q = (select(db.documents).where(db.documents.c.societe_id == soc['id'], db.documents.c.type == type)
             .order_by(db.documents.c.date.desc(), db.documents.c.id.desc()).limit(300))
        if statut == 'impaye':
            q = q.where(db.documents.c.statut == 'valide', metier.RESTE > 0)
        elif statut == 'retard':
            q = q.where(db.documents.c.statut.in_(metier.COMMANDE_OUVERTE), db.documents.c.echeance < date.today())
        elif statut == 'ouverte':
            q = q.where(db.documents.c.statut.in_(metier.COMMANDE_OUVERTE)).order_by(None).order_by(
                db.documents.c.echeance.is_(None), db.documents.c.echeance, db.documents.c.id)
        elif statut:
            q = q.where(db.documents.c.statut == statut)
        docs = cx.execute(q).mappings().all()
    return page(request, 'documents.html', u, soc, docs=docs, type=type, titre=TYPES[type], statut=statut)


@app.get('/documents/nouveau', response_class=HTMLResponse)
def document_nouveau(request: Request, type: str = 'facture', client: int = 0, retouche: int = 0):
    type = type if type in ('devis', 'commande', 'facture') else 'facture'
    u, soc = contexte(request, gerant=type != 'commande')
    doc = {'type': type, 'date': date.today(), 'client_id': client,
           'echeance': None if type == 'commande' else date.today() + timedelta(days=30)}
    lgs = []
    if retouche:  # retouche payante sur une facture déjà livrée : nouvelle facture, l'ancienne ne bouge pas
        try:
            with db.moteur().connect() as cx:
                orig, _ = metier.document(cx, soc['id'], retouche)
            doc.update(client_id=orig['client_id'], echeance=date.today(), note=f'Retouche sur {orig["numero"]}')
            lgs = [{'designation': f'Retouche sur {orig["numero"]}', 'quantite': 1, 'prix': '', 'tva': _tva(soc)}]
        except ErreurMetier:
            pass
    return _formulaire(request, u, soc, doc, lgs)


def _formulaire(request, u, soc, doc, lgs, erreur=''):
    with db.moteur().connect() as cx:
        cat = _catalogue(cx, soc['id'], vente=True)
        lieux = atelier.lieux_de_vente(cx, soc['id']) if soc['atelier'] else []
        cl = _clients(cx, soc['id'])
        livreurs = _livreurs(cx, soc['id'])
    livraison = sum(sum(metier.calcul_ligne(l['quantite'], l['prix'], 0, l['tva'])) for l in lgs if l.get('nature') == 'livraison')
    lgs = [l for l in lgs if l.get('nature') != 'livraison']
    if 'livraison' in doc:
        livraison = doc['livraison']
    return page(request, 'document_form.html', u, soc, livreurs=livreurs, lieux=lieux, livraison=livraison or '', doc=doc, lignes=lgs, clients=cl, erreur=erreur,
                catalogue_json=json.dumps([{'id': a['id'], 'nom': a['nom'], 'prix': a['prix_vente'], 'tva': a['tva']}
                                           for a in cat], ensure_ascii=False),
                lignes_json=json.dumps([{'art': l.get('article_id') or '', 'des': l['designation'], 'q': l['quantite'],
                                         'pu': l['prix'], 'rem': l.get('remise') or 0, 'tva': round(l['tva'] * 100, 4)}
                                        for l in lgs], ensure_ascii=False),
                tva_defaut=_tva(soc) * 100)


@app.post('/documents')
async def document_enreg(request: Request):
    f = await request.form()
    type_ = f.get('type') if f.get('type') in ('devis', 'commande', 'facture') else 'facture'
    doc_id = entier(f.get('id')) or None
    # un employé peut prendre une commande, au prix du catalogue ; le reste est réservé au gérant
    u, soc = contexte(request, gerant=type_ != 'commande' or bool(doc_id))
    libre, acompte = u['role'] == 'gerant', entier(f.get('acompte')) if type_ == 'commande' and not doc_id else 0
    d, ech = _date(f.get('date'), date.today()), _date(f.get('echeance'))
    brutes = _lignes_formulaire(f)
    try:
        with tx() as cx:
            lgs = metier.preparer_lignes(cx, soc['id'], brutes, prix_libre=libre, remise_max=soc['remise_max_employe'])
            lgs += metier.ligne_livraison(f.get('livraison'), _tva(soc))
            doc_id = metier.enregistrer_document(cx, soc['id'], u['id'], type_, entier(f.get('client_id')) or None, d,
                                                 lgs, note=(f.get('note') or '')[:1000], echeance=ech, doc_id=doc_id,
                                                 canal=f.get('canal') or 'boutique', livreur=f.get('livreur') or '',
                                                 lieu_id=entier(f.get('lieu_id')) or None)
            if acompte:
                metier.acompte_commande(cx, soc['id'], u['id'], doc_id, acompte, f.get('mode'))
            if f.get('valider') == '1' and type_ == 'facture':
                metier.valider_facture(cx, soc['id'], u['id'], doc_id)
    except ErreurMetier as e:
        lgs_aff = [{**b, 'quantite': metier._nombre(b['quantite']), 'prix': entier(b['prix']),
                    'remise': metier._nombre(b['remise'])} for b in brutes if b['designation'] or b['article_id']]
        return _formulaire(request, u, soc, {'id': entier(f.get('id')) or None, 'type': type_, 'date': d, 'echeance': ech,
                                             'canal': f.get('canal'), 'livreur': f.get('livreur'), 'lieu_id': entier(f.get('lieu_id')),
                                             'livraison': entier(f.get('livraison')), 'acompte': f.get('acompte'),
                                             'client_id': entier(f.get('client_id')), 'note': f.get('note')},
                           lgs_aff, erreur=str(e))
    if type_ == 'commande' and not entier(f.get('id')):
        with db.moteur().connect() as cx:
            doc, _ = metier.document(cx, soc['id'], doc_id)
        _notifier(soc, u, 'ventes', f'Commande : {montant(doc["total_ttc"], soc["devise_lib"])}',
                  f'{doc["numero"]} · {doc["client_nom"]}' + (f' · acompte {montant(acompte)}' if acompte else ''), f'/documents/{doc_id}')
        return aller(f'/documents/{doc_id}', ok=f'Commande {doc["numero"]} enregistrée.')
    return aller(f'/documents/{doc_id}', ok='Document enregistré.')


@app.get('/documents/{doc_id}', response_class=HTMLResponse)
def document_voir(request: Request, doc_id: int):
    u, soc = contexte(request)
    try:
        with db.moteur().connect() as cx:
            doc, lgs = metier.document(cx, soc['id'], doc_id)
            reglements = cx.execute(select(*metier.COLS_TRESO).where(db.tresorerie.c.document_id == doc_id,
                                                                db.tresorerie.c.societe_id == soc['id'])
                                    .order_by(db.tresorerie.c.date)).mappings().all()
            lies = cx.execute(select(db.documents.c.id, db.documents.c.type, db.documents.c.numero).where(
                db.documents.c.societe_id == soc['id'],
                (db.documents.c.origine_id == doc_id) | (db.documents.c.id == (doc['origine_id'] or -1)))).mappings().all()
            rendus = metier.quantites_retournees(cx, soc['id'], doc_id) if doc['type'] == 'facture' else {}
            ordres = atelier.liste_ordres(cx, soc['id'], document_id=doc_id) if soc['atelier'] and doc['type'] == 'commande' else []
            lieu = cx.execute(select(db.lieux.c.nom).where(db.lieux.c.id == doc['lieu_id'])).scalar() if doc['lieu_id'] else ''
    except ErreurMetier as e:
        return aller('/documents', erreur=str(e))
    t = metier.totaux(lgs)
    return page(request, 'document.html', u, soc, doc=doc, lignes=lgs, t=t, reglements=reglements, lies=lies, rendus=rendus, ordres=ordres, lieu=lieu,
                calcul=metier.calcul_ligne)


@app.get('/documents/{doc_id}/modifier', response_class=HTMLResponse)
def document_modifier(request: Request, doc_id: int):
    u, soc = contexte(request, gerant=True)
    try:
        with db.moteur().connect() as cx:
            doc, lgs = metier.document(cx, soc['id'], doc_id)
    except ErreurMetier as e:
        return aller('/documents', erreur=str(e))
    if doc['statut'] != ('recue' if doc['type'] == 'commande' else 'brouillon'):
        return aller(f'/documents/{doc_id}', erreur='Document validé : il ne peut plus être modifié.')
    return _formulaire(request, u, soc, doc, lgs)


@app.get('/documents/{doc_id}/pdf')
def document_pdf_route(request: Request, doc_id: int):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        try:
            doc, lgs = metier.document(cx, soc['id'], doc_id)
        except ErreurMetier as e:
            return aller('/documents', erreur=str(e))
        if doc['client_id']:
            c = cx.execute(select(db.clients).where(db.clients.c.id == doc['client_id'])).mappings().first()
            doc.update(client_adresse=c['adresse'], client_telephone=c['telephone'], client_niu=c['niu'])
    contenu = document_pdf(soc, doc, lgs)
    nom = f'{doc["type"].capitalize()}_{doc["numero"] or "brouillon"}.pdf'
    return Response(contenu, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="{nom}"'})


@app.post('/documents/{doc_id}/{action}')
async def document_action(request: Request, doc_id: int, action: str):
    gerant_seul = action not in ('encaisser', 'acompte', 'avancer', 'livrer')
    u, soc = contexte(request, gerant=gerant_seul)
    f = await request.form()
    cible, ok, paiement = f'/documents/{doc_id}', '', None
    try:
        with tx() as cx:
            if action == 'valider':
                ok = f'Facture {metier.valider_facture(cx, soc["id"], u["id"], doc_id)} validée.'
            elif action == 'convertir':
                vers = 'commande' if f.get('vers') == 'commande' else 'facture'
                fid = metier.convertir_devis(cx, soc['id'], u['id'], doc_id, vers)
                cible = f'/documents/{fid}'
                ok = ('Commande créée à partir du devis : encaissez l’acompte et indiquez la date promise.' if vers == 'commande'
                      else 'Facture créée en brouillon à partir du devis : vérifiez-la puis validez-la.')
            elif action == 'avancer':
                metier.statut_commande(cx, soc['id'], u['id'], doc_id, f.get('statut'))
                ok = f'Commande : {STATUTS_COMMANDE[f.get("statut")].lower()}.'
            elif action == 'acompte':
                metier.acompte_commande(cx, soc['id'], u['id'], doc_id, f.get('montant'), f.get('mode'))
                ok = 'Acompte enregistré, le reçu est prêt.'
                d, _ = metier.document(cx, soc['id'], doc_id)
                paiement = (f'Acompte reçu : {montant(entier(f.get("montant")), soc["devise_lib"])}',
                            f'{d["numero"]} · {d["client_nom"]} · {MODES_ENC.get(f.get("mode"), "")}')
            elif action == 'livrer':
                solde = entier(f.get('montant'))
                fid = metier.livrer_commande(cx, soc['id'], u['id'], doc_id, solde, f.get('mode'))
                d, _ = metier.document(cx, soc['id'], fid)
                cible, ok = f'/documents/{fid}', f'Commande livrée : facture {d["numero"]} créée.'
                paiement = (f'Commande livrée : {montant(d["total_ttc"], soc["devise_lib"])}',
                            f'{d["numero"]} · {d["client_nom"]}' + (f' · solde {montant(solde)} · {MODES_ENC.get(f.get("mode"), "")}' if solde else ''))
            elif action == 'annuler-commande':
                metier.annuler_commande(cx, soc['id'], u['id'], doc_id, f.get('mode') or '', (f.get('motif') or '').strip()[:200])
                ok = 'Commande annulée.'
            elif action == 'retour':
                quantites = {int(k[2:]): v for k, v in f.items() if k.startswith('r_') and k[2:].isdigit()}
                aid, rendu = metier.retour_partiel(cx, soc['id'], u['id'], doc_id, quantites, f.get('stock') == '1',
                                                   (f.get('motif') or '').strip()[:200], f.get('mode') or 'especes')
                cible = f'/documents/{aid}'
                ok = 'Retour enregistré' + (f' : {montant(rendu, soc["devise_lib"])} à rendre au client.' if rendu else '.')
            elif action == 'statut':
                metier.statut_devis(cx, soc['id'], u['id'], doc_id, f.get('statut'))
                ok = 'Statut du devis mis à jour.'
            elif action == 'avoir':
                aid = metier.annuler_par_avoir(cx, soc['id'], u['id'], doc_id, (f.get('motif') or '')[:200])
                cible, ok = f'/documents/{aid}', 'Avoir créé : la facture est annulée et le stock remis.'
            elif action == 'supprimer':
                metier.supprimer_brouillon(cx, soc['id'], u['id'], doc_id)
                cible, ok = '/documents?type=facture', 'Brouillon supprimé.'
            elif action == 'encaisser':
                metier.encaisser(cx, soc['id'], u['id'], doc_id, f.get('montant'), f.get('mode'), _date(f.get('date'), date.today()))
                ok = 'Règlement enregistré.'
                d, _ = metier.document(cx, soc['id'], doc_id)
                paiement = (f'Paiement reçu : {montant(entier(f.get("montant")), soc["devise_lib"])}',
                            f'{d["numero"]} · {d["client_nom"]} · {MODES_ENC.get(f.get("mode"), "")}')
            else:
                raise ErreurMetier('Action inconnue.')
    except ErreurMetier as e:
        return aller(cible, erreur=str(e))
    if paiement:
        _notifier(soc, u, 'ventes', *paiement, url=cible)
    return aller(cible, ok=ok)


# ------------------------------------------------------------------ caisse et trésorerie
@app.get('/caisse', response_class=HTMLResponse)
def caisse(request: Request, jour: str = ''):
    u, soc = contexte(request)
    j = _date(jour, date.today())
    with db.moteur().connect() as cx:
        mvts = metier.livre(cx, soc['id'], None, j, j)
        if u['role'] != 'gerant':   # un employé ne voit pas qui est payé
            mvts = [{**m, 'libelle': 'Salaires', 'a_justificatif': False} if m['categorie'] == 'salaires' and m['utilisateur_id'] != u['id'] else m
                    for m in mvts]
        s = metier.soldes(cx, soc['id'])
        theorique = metier.soldes(cx, soc['id'], j)['especes']
        cl = cx.execute(select(db.clotures, db.utilisateurs.c.nom).select_from(
            db.clotures.outerjoin(db.utilisateurs, db.utilisateurs.c.id == db.clotures.c.utilisateur_id))
            .where(db.clotures.c.societe_id == soc['id']).order_by(db.clotures.c.date.desc()).limit(10)).mappings().all()
        cloture_jour = metier._jour_cloture(cx, soc['id'], j)
        livreurs = _livreurs(cx, soc['id'])
    return page(request, 'caisse.html', u, soc, livreurs=livreurs, jour=j, mvts=mvts, soldes=s, theorique=theorique, clotures=cl,
                cloture_jour=cloture_jour, cat_r={k: v for k, v in CATEGORIES_RECETTES.items() if k not in metier.RUBRIQUES_INTERNES},
                cat_d={k: v for k, v in CATEGORIES_DEPENSES.items() if k not in metier.RUBRIQUES_INTERNES})


@app.post('/caisse/mouvement')
async def caisse_mouvement(request: Request):
    u, soc = contexte(request)
    f = await request.form()
    sens, d_lib = f.get('sens'), soc['devise_lib']
    libelle, valeur, cat = (f.get('libelle') or '').strip()[:300], entier(f.get('montant')), f.get('categorie')
    if u['role'] != 'gerant' and sens == 'recette' and cat not in ('autres_recettes',):
        return aller('/caisse', erreur='Réservé au gérant.')
    try:
        if cat in metier.RUBRIQUES_INTERNES:
            raise ErreurMetier('Choisissez une rubrique.')
        if sens == 'depense' and cat in ('achats_matieres', 'achats_marchandises'):
            with db.moteur().connect() as cx:
                atelier.exiger_commande(cx, soc, u['id'])
        if u['role'] != 'gerant' and f.get('mode') == PERSO:
            raise ErreurMetier('Réservé au gérant.')
        photo = metier.controler_photo(f.get('justificatif')) if sens == 'depense' else None
        seuil = soc['seuil_justificatif'] or 0
        if sens == 'depense' and seuil and valeur >= seuil and not photo and cat not in metier.SANS_JUSTIFICATIF:
            raise ErreurMetier(f'Photo du reçu obligatoire à partir de {montant(seuil, d_lib)}.')
        limite = soc['seuil_validation'] or 0
        if sens == 'depense' and u['role'] != 'gerant' and limite and valeur >= limite:
            if f.get('mode') not in MODES or cat not in CATEGORIES_DEPENSES:
                raise ErreurMetier('Choisissez une rubrique et un compte.')
            titre = f'Dépense de {montant(valeur, d_lib)}'
            detail = f'{libelle or CATEGORIES_DEPENSES[cat]} · {CATEGORIES_DEPENSES[cat]} · {MODES[f.get("mode")]}'
            with tx() as cx:
                metier.creer_demande(cx, soc['id'], u['id'], 'depense', titre, detail, valeur,
                                     {'mode': f.get('mode'), 'categorie': cat, 'libelle': libelle, 'montant': valeur,
                                      'tva': entier(f.get('tva')), 'tiers': (f.get('tiers') or '').strip()[:200], 'justificatif': photo})
            _notifier(soc, u, 'demandes', f'À valider : {titre}', detail[:120], '/demandes')
            return aller('/demandes', ok='Dépense envoyée au gérant : elle sera enregistrée dès son accord. Ne sortez pas l’argent avant.')
        with tx() as cx:
            metier.mouvement(cx, soc['id'], u['id'], sens, f.get('mode'), cat, libelle, valeur,
                             _date(f.get('date'), date.today()) if u['role'] == 'gerant' else date.today(),
                             tva=f.get('tva') or 0, tiers=(f.get('tiers') or '').strip(), justificatif=photo)
    except ErreurMetier as e:
        return aller('/caisse', erreur=str(e))
    cats = CATEGORIES_RECETTES if sens == 'recette' else CATEGORIES_DEPENSES
    libelle = libelle or cats.get(cat, '')
    _notifier(soc, u, 'ventes' if sens == 'recette' else 'depenses',
              f'{"Recette" if sens == "recette" else "Dépense"} : {montant(valeur, d_lib)}',
              f'{libelle[:80]} · {MODES_ENC.get(f.get("mode"), "")}', '/caisse')
    return aller('/caisse', ok=('Recette' if sens == 'recette' else 'Dépense') + ' enregistrée.')


@app.post('/caisse/cloture')
async def caisse_cloture(request: Request):
    u, soc = contexte(request)
    f = await request.form()
    try:
        with tx() as cx:
            _, ecart = metier.cloturer_caisse(cx, soc['id'], u['id'], f.get('compte'), (f.get('note') or '')[:300])
    except ErreurMetier as e:
        return aller('/caisse', erreur=str(e))
    if ecart:
        _notifier(soc, u, 'ecarts', f'Écart de caisse : {"+" if ecart > 0 else "−"}{montant(abs(ecart), soc["devise_lib"])}',
                  'Excédent à la clôture' if ecart > 0 else 'Argent manquant à la clôture', '/caisse')
        return aller('/caisse', erreur=f'Caisse clôturée avec un écart de {montant(ecart, soc["devise_lib"])} '
                                       f'({"excédent" if ecart > 0 else "manquant"}). Le gérant est informé.')
    return aller('/caisse', ok='Caisse clôturée, aucun écart.')


def _piece(cx, sid, mid):
    return cx.execute(select(db.tresorerie).where(db.tresorerie.c.id == mid, db.tresorerie.c.societe_id == sid)).mappings().first()


def _image(data_uri):
    entete, contenu = data_uri.split(',', 1)
    return Response(base64.b64decode(contenu), media_type='image/png' if 'image/png' in entete else 'image/jpeg',
                    headers={'Content-Disposition': 'inline', 'Cache-Control': 'private, max-age=3600'})


@app.get('/tresorerie/{mid}/justificatif')
def justificatif(request: Request, mid: int):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        m = _piece(cx, soc['id'], mid)
    if not m or not m['justificatif'] or (u['role'] != 'gerant' and m['utilisateur_id'] != u['id']):
        return aller('/caisse', erreur='Justificatif introuvable.')
    return _image(m['justificatif'])


@app.get('/recus/{mid}/pdf')
def recu(request: Request, mid: int):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        m = _piece(cx, soc['id'], mid)
        if not m or not m['recu']:
            return aller('/caisse', erreur='Reçu introuvable.')
        doc, _ = metier.document(cx, soc['id'], m['document_id'])
        # total versé à la date de ce reçu : un reçu réimprimé plus tard reste identique
        verse = cx.execute(select(func.coalesce(func.sum(case((db.tresorerie.c.sens == 'recette', db.tresorerie.c.montant),
                                                              else_=-db.tresorerie.c.montant)), 0)).where(
            db.tresorerie.c.document_id == doc['id'], db.tresorerie.c.annule.is_(False), db.tresorerie.c.id <= mid)).scalar()
        par = cx.execute(select(db.utilisateurs.c.nom).where(db.utilisateurs.c.id == m['utilisateur_id'])).scalar()
    contenu = recu_pdf(soc, dict(m), doc, int(verse), MODES_ENC.get(m['mode'], m['mode']), par or '')
    return Response(contenu, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="Recu_{m["recu"]}.pdf"'})


@app.post('/tresorerie/{mid}/annuler')
async def tresorerie_annuler(request: Request, mid: int):
    u, soc = contexte(request, gerant=True)
    try:
        with tx() as cx:
            metier.annuler_mouvement(cx, soc['id'], u['id'], mid)
    except ErreurMetier as e:
        return aller('/livres', erreur=str(e))
    return aller('/livres', ok='Mouvement annulé (visible dans l’historique).')


@app.get('/livres', response_class=HTMLResponse)
def livres(request: Request, mois: str = '', sens: str = 'recette'):
    u, soc = contexte(request, gerant=True)
    mois = _mois(mois)
    debut, fin = metier.periode_mois(mois)
    sens = sens if sens in ('recette', 'depense') else 'recette'
    with db.moteur().connect() as cx:
        mvts = metier.livre(cx, soc['id'], sens, debut, fin)
        tva = metier.tva_periode(cx, soc['id'], debut, fin)
    cats = CATEGORIES_RECETTES if sens == 'recette' else CATEGORIES_DEPENSES
    return page(request, 'livres.html', u, soc, mois=mois, sens=sens, mois_options=metier.options_mois(mois), mvts=mvts, cats=cats, tva=tva,
                total=sum(m['montant'] for m in mvts))


@app.get('/livres/export')
def livres_export(request: Request, periode: str = ''):
    u, soc = contexte(request, gerant=True)
    try:
        debut, fin = exports.mois_ou_annee(periode or date.today().strftime('%Y-%m'))
    except ValueError:
        return aller('/livres', erreur='Période invalide.')
    with db.moteur().connect() as cx:
        contenu = exports.livres(cx, soc, debut, fin)
    nom = f'Livres_{soc["raison_sociale"][:30].replace(" ", "_")}_{periode}.xlsx'
    return Response(contenu, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{quote(nom)}"'})


@app.get('/export/tout')
def export_tout(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        contenu = exports.toutes_donnees(cx, soc)
    with tx() as cx:
        metier.tracer(cx, soc['id'], u['id'], 'export_complet')
    return Response(contenu, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="Donnees_{date.today():%Y%m%d}.xlsx"'})


# ------------------------------------------------------------------ comptes, demandes, contrôles
@app.get('/comptes', response_class=HTMLResponse)
def comptes(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        s, g = metier.soldes(cx, soc['id']), metier.compte_gerant(cx, soc['id'])
        rap = metier.derniers_rapprochements(cx, soc['id'])
    derniers = {}
    for r in rap:
        derniers.setdefault(r['mode'], r)
    return page(request, 'comptes.html', u, soc, soldes=s, gerant_compte=g, rapprochements=rap, derniers=derniers,
                total=sum(s[m] for m in MODES))


@app.post('/comptes/virement')
async def comptes_virement(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            metier.virement(cx, soc['id'], u['id'], f.get('de'), f.get('vers'), f.get('montant'), (f.get('note') or '').strip()[:150])
    except ErreurMetier as e:
        return aller('/comptes', erreur=str(e))
    return aller('/comptes', ok='Virement enregistré.')


@app.post('/comptes/rapprochement')
async def comptes_rapprochement(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            ecart = metier.rapprocher(cx, soc['id'], u['id'], f.get('mode'), f.get('solde'), (f.get('note') or '').strip())
    except ErreurMetier as e:
        return aller('/comptes', erreur=str(e))
    if not ecart:
        return aller('/comptes', ok=f'{MODES[f.get("mode")]} : le kit et le relevé sont identiques.')
    cause = 'il y a plus d’argent sur le relevé : une vente n’a sans doute pas été saisie' if ecart > 0 else \
        'il manque de l’argent sur le relevé : cherchez une dépense, un retrait ou des frais non saisis'
    return aller('/comptes', erreur=f'{MODES[f.get("mode")]} : écart de {montant(ecart, soc["devise_lib"])}, {cause}.')


@app.get('/demandes', response_class=HTMLResponse)
def demandes(request: Request):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        rows = metier.liste_demandes(cx, soc['id'], None if u['role'] == 'gerant' else u['id'])
    return page(request, 'demandes.html', u, soc, attente=[d for d in rows if d['statut'] == 'attente'],
                traitees=[d for d in rows if d['statut'] != 'attente'])


@app.get('/demandes/{did}/justificatif')
def demande_justificatif(request: Request, did: int):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        d = cx.execute(select(db.demandes).where(db.demandes.c.id == did, db.demandes.c.societe_id == soc['id'])).mappings().first()
    photo = json.loads(d['contenu']).get('justificatif') if d and (u['role'] == 'gerant' or d['utilisateur_id'] == u['id']) else None
    return _image(photo) if photo else aller('/demandes', erreur='Justificatif introuvable.')


@app.post('/demandes/{did}/{decision}')
async def demande_decider(request: Request, did: int, decision: str):
    u, soc = contexte(request, gerant=True)
    if decision not in ('accepter', 'refuser'):
        return aller('/demandes', erreur='Action inconnue.')
    try:
        with tx() as cx:
            metier.decider_demande(cx, soc['id'], u['id'], did, decision == 'accepter')
    except ErreurMetier as e:
        return aller('/demandes', erreur=str(e))
    return aller('/demandes', ok='Demande acceptée et enregistrée.' if decision == 'accepter' else 'Demande refusée.')


@app.get('/controles', response_class=HTMLResponse)
def controles(request: Request, mois: str = ''):
    u, soc = contexte(request, gerant=True)
    mois = _mois(mois)
    debut, fin = metier.periode_mois(mois)
    with db.moteur().connect() as cx:
        c = metier.controles(cx, soc['id'], debut, fin, soc['seuil_justificatif'] or 0)
        ca = atelier.controles(cx, soc['id'], debut, fin) if soc['atelier'] else None
        cumuls = pilotage.cumul_achats(cx, soc['id'], debut, fin)
    return page(request, 'controles.html', u, soc, c=c, ca=ca, cumuls=cumuls, mois=mois, mois_options=metier.options_mois(mois))


# ------------------------------------------------------------------ stocks
@app.post('/stocks/offert')
async def stocks_offert(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            metier.offrir(cx, soc['id'], u['id'], entier(f.get('article_id')), f.get('quantite'), f.get('beneficiaire') or '',
                          f.get('motif') or '')
    except ErreurMetier as e:
        return aller('/stocks', erreur=str(e))
    return aller('/stocks', ok='Article offert enregistré : il sort du stock, sans vente.')


@app.get('/stocks', response_class=HTMLResponse)
def stocks(request: Request, nature: str = ''):
    u, soc = contexte(request)
    with db.moteur().connect() as cx:
        cat = [a for a in _catalogue(cx, soc['id']) if a['type'] == 'produit']
        mvts = cx.execute(select(db.stock_mvts, db.articles.c.nom).select_from(
            db.stock_mvts.join(db.articles, db.articles.c.id == db.stock_mvts.c.article_id))
            .where(db.stock_mvts.c.societe_id == soc['id']).order_by(db.stock_mvts.c.id.desc()).limit(40)).mappings().all()
        lieux = atelier.liste_lieux(cx, soc['id'], actifs=False) if soc['atelier'] else []
        ailleurs = atelier.stocks_par_lieu(cx, soc['id']) if soc['atelier'] else {}
        par_commande = atelier.taches_separees(cx, soc, u['id'])
    valeur = round(sum(max(a['stock'], 0) * a['cump'] for a in cat))
    par_nature = {k: round(sum(max(a['stock'], 0) * a['cump'] for a in cat if a['nature'] == k)) for k in metier.NATURES}
    cat = [a for a in cat if not a['est_modele'] and (not nature or a['nature'] == nature)]
    return page(request, 'stocks.html', u, soc, articles=cat, mvts=mvts, lieux={l['id']: l for l in lieux}, ailleurs=ailleurs,
                nature=nature, par_nature=par_nature, valeur=valeur, par_commande=par_commande)


@app.post('/stocks/entree')
async def stocks_entree(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            if f.get('paiement') in MODES:
                atelier.exiger_commande(cx, soc, u['id'])
            metier.entree_stock(cx, soc['id'], u['id'], entier(f.get('article_id')), f.get('quantite'), f.get('cout'),
                                (f.get('fournisseur') or '').strip(), f.get('paiement') or None)
    except ErreurMetier as e:
        return aller('/stocks', erreur=str(e))
    if f.get('paiement') in MODES:
        try:
            total = round(float(str(f.get('quantite')).replace(',', '.')) * float(str(f.get('cout')).replace(',', '.')))
        except ValueError:
            total = 0
        _notifier(soc, u, 'depenses', f'Achat de stock payé : {montant(total, soc["devise_lib"])}',
                  f'{(f.get("fournisseur") or "Achat").strip()[:80]} · {MODES[f["paiement"]]}', '/stocks')
    return aller('/stocks', ok='Entrée en stock enregistrée.')


def _inventaire(request, u, soc, lieu_id, ecarts=None, erreur=''):
    with db.moteur().connect() as cx:
        cat = [a for a in _catalogue(cx, soc['id']) if a['type'] == 'produit' and not a['est_modele']]
        lieux = atelier.liste_lieux(cx, soc['id']) if soc['atelier'] else []
        lieu = next((l for l in lieux if l['id'] == lieu_id), lieux[0] if lieux else None)
        if lieu:
            present = {a['id']: a['quantite'] for a in atelier.contenu_lieu(cx, soc['id'], lieu)}
            cat = [{**a, 'stock': present.get(a['id'], 0)} for a in cat]
    return page(request, 'inventaire.html', u, soc, articles=cat, ecarts=ecarts, lieux=lieux, lieu=lieu, erreur=erreur)


@app.get('/stocks/inventaire', response_class=HTMLResponse)
def inventaire_form(request: Request, lieu: int = 0):
    u, soc = contexte(request, gerant=True)
    return _inventaire(request, u, soc, lieu)


@app.post('/stocks/inventaire', response_class=HTMLResponse)
async def inventaire(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    comptes = {k[2:]: v for k, v in f.items() if k.startswith('a_') and str(v).strip() != ''}
    lieu = entier(f.get('lieu_id'))
    try:
        with tx() as cx:
            ecarts = metier.inventaire(cx, soc['id'], u['id'], comptes, lieu or None)
    except ErreurMetier as e:
        return _inventaire(request, u, soc, lieu, erreur=str(e))
    return _inventaire(request, u, soc, lieu, ecarts)


# ------------------------------------------------------------------ tableau de bord et historique
@app.get('/tableau', response_class=HTMLResponse)
def tableau(request: Request, mois: str = ''):
    u, soc = contexte(request)
    if u['role'] != 'gerant':
        # garde le message éventuel (?ok=, ?erreur=)
        return RedirectResponse(u['accueil'] + (f'?{request.url.query}' if request.url.query else ''), 303)
    mois = _mois(mois)
    with db.moteur().connect() as cx:
        tb = metier.complements_tableau(cx, soc['id'], metier.tableau_de_bord(cx, soc['id'], mois))
        plus = pilotage.complements(cx, soc['id'], tb)
        suivi = atelier.synthese(cx, soc['id']) if soc['atelier'] else None
        vide = not cx.execute(select(db.articles.c.id).where(db.articles.c.societe_id == soc['id'])).first()
    return page(request, 'tableau.html', u, soc, tb=tb, plus=plus, suivi=suivi, vide=vide, mois_options=metier.options_mois(mois))


# ------------------------------------------------------------------ notifications
@app.get('/notifications', response_class=HTMLResponse)
def notifications(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        r = notifs.reglages(cx, u['id'])
        apps = notifs.appareils(cx, u['id'])
    return page(request, 'notifications.html', u, soc, reglages=r, appareils=apps, prefs=notifs.PREFS,
                cle_vapid=notifs.cle_publique(), push_actif=notifs.actif())


@app.post('/notifications/reglages')
async def notifications_reglages(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    with tx() as cx:
        notifs.enregistrer_reglages(cx, u['id'], soc['id'], {k: f.get(k) == '1' for k in (*notifs.PREFS, 'miennes')})
    return aller('/notifications', ok='Préférences enregistrées.')


@app.post('/notifications/abonnement')
async def notifications_abonnement(request: Request):
    u, soc = contexte(request, gerant=True)
    try:
        d = await request.json()
        with tx() as cx:
            notifs.abonner(cx, u['id'], soc['id'], str(d.get('endpoint') or ''), str((d.get('keys') or {}).get('p256dh') or ''),
                           str((d.get('keys') or {}).get('auth') or ''), str(d.get('appareil') or ''))
    except Exception as e:
        print('push abonnement refusé', json.dumps({'u': u['id'], 'erreur': repr(e)[:300]}), flush=True)
        return Response(json.dumps({'ok': False}), status_code=400, media_type='application/json')
    return {'ok': True}


@app.post('/notifications/journal')
async def notifications_journal(request: Request):
    """Le navigateur signale ici un échec d'activation, visible dans les journaux du serveur."""
    u, soc = contexte(request, gerant=True)
    try:
        d = await request.json()
    except Exception:
        d = {}
    print('push echec client', json.dumps({'u': u['id'], 'etape': str(d.get('etape'))[:40], 'erreur': str(d.get('erreur'))[:300],
                                           'ua': str(d.get('ua'))[:200]}, ensure_ascii=False), flush=True)
    return {'ok': True}


@app.post('/notifications/desabonnement')
async def notifications_desabonnement(request: Request):
    u, soc = contexte(request, gerant=True)
    try:
        d = await request.json()
    except Exception:
        d = {}
    with tx() as cx:
        notifs.desabonner(cx, u['id'], str(d.get('endpoint') or ''))
    return {'ok': True}


@app.post('/notifications/test')
async def notifications_test(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        apps = notifs.appareils(cx, u['id'])
    n = 0
    for a in apps:
        try:
            code = notifs.pousser(a, {'titre': 'Notifications activées', 'texte': f'Vous serez prévenu ici pour {soc["raison_sociale"]}.',
                                      'url': '/notifications', 'tag': 'test'})
            n += code < 300
            if code >= 300:
                print('push test refusé', code, a['endpoint'][:40], flush=True)
        except Exception as e:
            print('push test échoué', repr(e)[:300], flush=True)
    if not n:
        return aller('/notifications', erreur='Aucun appareil n’a reçu la notification. Réactivez-les sur cet appareil.')
    return aller('/notifications', ok=f'Notification de test envoyée sur {n} appareil{"s" if n > 1 else ""}.')


@app.get('/historique', response_class=HTMLResponse)
def historique(request: Request):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        rows = cx.execute(select(db.journal, db.utilisateurs.c.nom).select_from(
            db.journal.outerjoin(db.utilisateurs, db.utilisateurs.c.id == db.journal.c.utilisateur_id))
            .where(db.journal.c.societe_id == soc['id']).order_by(db.journal.c.id.desc()).limit(300)).mappings().all()
    return page(request, 'historique.html', u, soc, rows=rows)


# ------------------------------------------------------------------ recherche
@app.get('/recherche', response_class=HTMLResponse)
def recherche(request: Request, q: str = ''):
    u, soc = contexte(request)
    q = q.strip()[:80]
    res = {'documents': [], 'clients': [], 'articles': []}
    if len(q) >= 2:
        motif = f'%{q.lower()}%'
        with db.moteur().connect() as cx:
            if 'vendre' in u['droits']:
                res['documents'] = cx.execute(select(db.documents).where(
                    db.documents.c.societe_id == soc['id'],
                    func.lower(func.coalesce(db.documents.c.numero, '')).like(motif) | func.lower(db.documents.c.client_nom).like(motif))
                    .order_by(db.documents.c.date.desc()).limit(20)).mappings().all()
                res['clients'] = cx.execute(select(db.clients).where(
                    db.clients.c.societe_id == soc['id'], db.clients.c.actif.is_(True),
                    func.lower(db.clients.c.nom).like(motif) | db.clients.c.telephone.like(motif)).limit(20)).mappings().all()
            res['articles'] = cx.execute(select(db.articles).where(
                db.articles.c.societe_id == soc['id'], db.articles.c.actif.is_(True),
                func.lower(db.articles.c.nom).like(motif) | func.lower(db.articles.c.reference).like(motif)).limit(20)).mappings().all()
    return page(request, 'recherche.html', u, soc, q=q, res=res)


# ------------------------------------------------------------------ option « Atelier »
from .atelier_web import routes as _routes_atelier  # noqa: E402  (a besoin des fonctions ci-dessus)

app.include_router(_routes_atelier)

# ------------------------------------------------------------------ pilotage : créances, budget, paie, immobilisations, organisation
from .pilotage_web import routes as _routes_pilotage  # noqa: E402

app.include_router(_routes_pilotage)
