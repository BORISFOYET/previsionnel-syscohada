"""Espace participants des séminaires : accès personnel (code + téléphone, un seul appareil), outils promis,
prévisionnel nominatif verrouillé sur une société, attestation de formation, page admin.

Variables d'environnement :
- PARTICIPANTS_DATABASE_URL, PARTICIPANTS_SCHEMA : base (Supabase en production, SQLite en local) ;
- ADMIN_PARTICIPANTS : mot de passe de la page /participants/admin (page fermée tant qu'il n'est pas défini) ;
- SECRET_KEY : signature des cookies de session (obligatoire en production) ;
- URL_SITE : adresse publique du site, pour les liens envoyés et le QR code des attestations.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import yaml
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import attestation
from . import participants_db as db
from .generation import contexte_outil, produire, theme_depuis
from .moteur.formulaire import ErreurSaisie, normaliser_societe

ICI = Path(__file__).resolve().parent
tpl = Jinja2Templates(directory=ICI / 'templates')
router = APIRouter(prefix='/participants')

EVENEMENTS = {'connexion': 'Connexion', 'appareil_lie': 'Appareil lié', 'generation': 'Prévisionnel généré',
              'attestation': 'Attestation téléchargée', 'document': 'Document téléchargé', 'refus_code': 'Code inconnu', 'refus_telephone': 'Mauvais téléphone',
              'refus_bloque': 'Accès bloqué', 'refus_appareil': 'Autre appareil refusé', 'refus_societe': 'Autre société refusée',
              'refus_admin': 'Mot de passe admin faux', 'admin_reinit_appareil': 'Admin : appareil libéré',
              'admin_reinit_societe': 'Admin : société libérée', 'admin_bloquer': 'Admin : bloqué',
              'admin_debloquer': 'Admin : débloqué', 'admin_nouveau_code': 'Admin : nouveau code',
              'admin_modifier': 'Admin : fiche modifiée', 'admin_ajout': 'Admin : ajout', 'admin_signature': 'Admin : signature'}


def _local(d):  # heure de Douala (UTC+1)
    return (d + dt.timedelta(hours=1)).strftime('%d/%m/%Y %H:%M') if d else ''


def _appareil(ua):
    ua = ua or ''
    os_ = next((n for k, n in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android'), ('Windows', 'Windows'),
                               ('Mac OS', 'Mac'), ('Linux', 'Linux')) if k in ua), '')
    nav = next((n for k, n in (('Edg/', 'Edge'), ('OPR/', 'Opera'), ('SamsungBrowser', 'Samsung'), ('Chrome/', 'Chrome'),
                               ('Firefox/', 'Firefox'), ('Safari/', 'Safari')) if k in ua), '')
    return ' · '.join(x for x in (os_, nav) if x) or (ua[:40] if ua else '')


tpl.env.filters.update(local=_local, appareil=_appareil, evenement=lambda t: EVENEMENTS.get(t, t))

SECRET = (os.environ.get('SECRET_KEY') or 'a-changer-en-production').encode()
HTTPS = os.environ.get('HTTPS', '1') == '1'
C_APPAREIL, C_SESSION, C_ADMIN = 'acc_appareil', 'acc_part', 'acc_admin'
CONTACT = '+237 679 843 031'


@lru_cache(maxsize=1)
def contenu():
    return yaml.safe_load((ICI / 'content' / 'participants.yml').read_text(encoding='utf-8'))


def formation(cle):
    return contenu()['formations'].get(cle) or next(iter(contenu()['formations'].values()))


def formation_par_defaut():
    return next(iter(contenu()['formations']))


def url_site(request):
    return (os.environ.get('URL_SITE') or str(request.base_url)).rstrip('/')


# ---- jetons signés ----
def signer(d, duree):
    d = {**d, 'e': int(time.time()) + duree}
    corps = base64.urlsafe_b64encode(json.dumps(d).encode()).decode()
    return corps + '.' + hmac.new(SECRET, corps.encode(), hashlib.sha256).hexdigest()


def lire(j):
    try:
        corps, sig = (j or '').rsplit('.', 1)
        if not hmac.compare_digest(sig, hmac.new(SECRET, corps.encode(), hashlib.sha256).hexdigest()):
            return None
        d = json.loads(base64.urlsafe_b64decode(corps))
        return d if d.get('e', 0) > time.time() else None
    except Exception:
        return None


def _cookie(r, nom, valeur, age, strict=False):
    r.set_cookie(nom, valeur, max_age=age, httponly=True, secure=HTTPS, samesite='strict' if strict else 'lax',
                 path='/participants')


def contexte_req(request):
    ip = (request.headers.get('x-forwarded-for') or (request.client.host if request.client else '') or '').split(',')[0].strip()
    return {'ip': ip, 'navigateur': request.headers.get('user-agent', '')}


def participant_connecte(request):
    """Participant de la session si la session est valide, l'accès actif et l'appareil toujours le même."""
    s = lire(request.cookies.get(C_SESSION))
    if not s or 'p' not in s:
        return None
    p = db.par_id(s['p'])
    if not p or p['statut'] != 'actif' or not p['appareil']:
        return None
    if p['appareil'] != s.get('a') or p['appareil'] != db.empreinte(request.cookies.get(C_APPAREIL)):
        return None
    return p


def _liaison_recente(p, ctx, minutes=15):
    le = p.get('appareil_le')
    return bool(le) and (p.get('appareil_info') or '') == ctx['navigateur'][:300] and \
        (db.maintenant() - le).total_seconds() < minutes * 60


def _page_connexion(request, erreur='', code='', telephone='', statut=200):
    return tpl.TemplateResponse(request, 'participants_connexion.html',
                                {'erreur': erreur, 'code': code, 'telephone': telephone, 'contact': CONTACT}, status_code=statut)


# ---- participant ----
@router.get('', response_class=HTMLResponse)
@router.get('/', response_class=HTMLResponse)
def espace(request: Request):
    p = participant_connecte(request)
    if not p:
        return _page_connexion(request)
    f = formation(p['formation'])
    return tpl.TemplateResponse(request, 'participants_espace.html', {'p': p, 'f': f, 'contact': CONTACT})


@router.post('/connexion')
def connexion(request: Request, code: str = Form(''), telephone: str = Form('')):
    ctx = contexte_req(request)
    p = db.par_code(code)
    if not p:
        db.noter('refus_code', None, f'code saisi : {code[:30]}', **ctx)
        return _page_connexion(request, 'Code ou numéro de téléphone incorrect.', code, telephone, 401)
    if not db.meme_tel(telephone, p['telephone']):
        db.noter('refus_telephone', p['id'], f'téléphone saisi : {telephone[:30]}', **ctx)
        return _page_connexion(request, 'Code ou numéro de téléphone incorrect.', code, telephone, 401)
    if p['statut'] != 'actif':
        db.noter('refus_bloque', p['id'], '', **ctx)
        return _page_connexion(request, f"Cet accès est suspendu. Contactez ACCOUNT'S au {CONTACT}.", code, telephone, 403)
    jeton = request.cookies.get(C_APPAREIL)
    nouveau_jeton = None
    if p['appareil'] and db.empreinte(jeton) != p['appareil'] and _liaison_recente(p, ctx):
        # Double envoi du formulaire juste après la 1re liaison (réseau lent) : le navigateur n'a gardé
        # que la dernière réponse, donc pas le bon jeton. Même navigateur, quelques minutes : on relie.
        p = {**p, 'appareil': None}
    if not p['appareil']:  # première connexion : l'accès est lié à cet appareil
        if not jeton:
            jeton = nouveau_jeton = secrets.token_urlsafe(32)
        db.modifier(p['id'], appareil=db.empreinte(jeton), appareil_info=ctx['navigateur'][:300], appareil_le=db.maintenant())
        db.noter('appareil_lie', p['id'], '', **ctx)
        p = db.par_id(p['id'])
    elif db.empreinte(jeton) != p['appareil']:
        db.noter('refus_appareil', p['id'], 'connexion depuis un autre appareil', **ctx)
        return _page_connexion(request, "Cet accès est déjà activé sur un autre appareil. Il est personnel et ne fonctionne "
                                        "que sur un seul téléphone ou ordinateur. Si vous avez changé d'appareil, écrivez à "
                                        f"ACCOUNT'S sur WhatsApp au {CONTACT} pour le transférer.", code, telephone, 403)
    db.modifier(p['id'], nb_connexions=(p['nb_connexions'] or 0) + 1, derniere_connexion=db.maintenant())
    db.noter('connexion', p['id'], '', **ctx)
    r = RedirectResponse('/participants', 303)
    if nouveau_jeton:
        _cookie(r, C_APPAREIL, nouveau_jeton, 400 * 86400)
    _cookie(r, C_SESSION, signer({'p': p['id'], 'a': p['appareil']}, 30 * 86400), 30 * 86400)
    return r


@router.get('/deconnexion')
def deconnexion():
    r = RedirectResponse('/participants', 303)
    r.delete_cookie(C_SESSION, path='/participants')  # le cookie d'appareil reste : il identifie cet appareil
    return r


@router.get('/previsionnel', response_class=HTMLResponse)
def previsionnel(request: Request):
    p = participant_connecte(request)
    if not p:
        return RedirectResponse('/participants', 303)
    return tpl.TemplateResponse(request, 'outil.html', contexte_outil(p['societe'], espace=p['nom'],
                                                                     action_generer='/participants/generer'))


@router.post('/generer')
async def generer(request: Request, donnees: str = Form(...), logo: UploadFile | None = None,
                  primaire: str = Form('#331C77'), secondaire: str = Form('#FF2FED'), police: str = Form('Calibri')):
    p = participant_connecte(request)
    if not p:
        return JSONResponse({'erreur': 'Session expirée : reconnectez-vous à votre espace participant.'}, 401)
    try:
        d = json.loads(donnees)
        soc = (normaliser_societe(d.get('societe')) or '')[:180]
        if not soc:
            raise ErreurSaisie('Indiquez la raison sociale.')
        if p['societe'] and p['societe'] != soc:
            db.noter('refus_societe', p['id'], f'société demandée : {soc}', **contexte_req(request))
            return JSONResponse({'erreur': f"Votre accès est lié à la société {p['societe']}. Il permet de produire le "
                                           "prévisionnel d'une seule société."}, 403)
        fil = f"Licence nominative : {p['nom']} — usage personnel, ne pas diffuser"
        nom, octets, resume = await produire(d, theme_depuis(primaire, secondaire, police, filigrane=fil), logo)
        valeurs = {'nb_generations': (p['nb_generations'] or 0) + 1}
        if not p['societe']:
            valeurs.update(societe=soc, societe_le=db.maintenant())
        db.modifier(p['id'], **valeurs)
        db.noter('generation', p['id'], soc, **contexte_req(request))
    except ErreurSaisie as e:
        return JSONResponse({'erreur': str(e)}, 400)
    except json.JSONDecodeError:
        return JSONResponse({'erreur': 'Données du formulaire illisibles.'}, 400)
    return Response(octets, media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="{nom}"',
        'X-Resume': base64.b64encode(json.dumps(resume).encode()).decode()})


def _pdf_attestation(request, p):
    f = formation(p['formation'])
    num = attestation.numero(f, p)
    pdf = attestation.generer(p, f, contenu()['cabinet'], f'{url_site(request)}/participants/verifier/{num}',
                              signature=db.lire_fichier('signature'))
    nom = 'Attestation_formation_' + ''.join(ch if ch.isalnum() else '_' for ch in p['nom']).strip('_') + '.pdf'
    return Response(pdf, media_type='application/pdf', headers={'Content-Disposition': f'attachment; filename="{nom}"'})


@router.get('/attestation')
def mon_attestation(request: Request):
    p = participant_connecte(request)
    if not p:
        return RedirectResponse('/participants', 303)
    db.noter('attestation', p['id'], '', **contexte_req(request))
    return _pdf_attestation(request, p)


TYPES_MIME = {'.pdf': 'application/pdf', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
              '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
              '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}


@router.get('/document/{cle}')
def document(request: Request, cle: str):
    """Documents du séminaire : chiffrés dans le dépôt (public), déchiffrés ici pour un participant connecté."""
    p = participant_connecte(request)
    if not p:
        return RedirectResponse('/participants', 303)
    doc = next((d for o in formation(p['formation']).get('outils', []) for d in o.get('documents', []) if d['cle'] == cle), None)
    chemin = ICI / 'data' / 'documents' / f'{cle}.bin'
    cle_dechiffrement = os.environ.get('DOCUMENTS_KEY')
    if not doc or not chemin.exists() or not cle_dechiffrement:
        return PlainTextResponse('Document indisponible.', 404)
    from cryptography.fernet import Fernet
    contenu_ = Fernet(cle_dechiffrement.encode()).decrypt(chemin.read_bytes())
    db.noter('document', p['id'], doc['titre'], **contexte_req(request))
    ext = Path(doc['fichier']).suffix.lower()
    return Response(contenu_, media_type=TYPES_MIME.get(ext, 'application/octet-stream'),
                    headers={'Content-Disposition': f'attachment; filename="{doc["fichier"]}"'})


@router.get('/verifier/{num}', response_class=HTMLResponse)
def verifier(request: Request, num: str):
    p = f = None
    try:
        pid = int(num.rsplit('-', 1)[1])
        cand = db.par_id(pid)
        if cand and attestation.numero(formation(cand['formation']), cand) == num:
            p, f = cand, formation(cand['formation'])
    except (ValueError, IndexError):
        pass
    return tpl.TemplateResponse(request, 'participants_verifier.html', {'p': p, 'f': f, 'num': num},
                                status_code=200 if p else 404)


# ---- admin ----
def admin_ok(request):
    s = lire(request.cookies.get(C_ADMIN))
    return bool(s and s.get('adm') and os.environ.get('ADMIN_PARTICIPANTS'))


def message_invitation(request, p):
    f = formation(p['formation'])
    return (f"Bonjour {p['nom']},\n\n"
            f"Merci d'avoir participé au {f['titre'].lower()} d'ACCOUNT'S du {f['date_texte']}. "
            "Comme promis, votre espace participant est prêt. Vous y trouverez votre attestation de formation, "
            "votre accès personnel au prévisionnel financier SYSCOHADA et tous les supports du séminaire "
            "(cas pratique NOVAGRI : business plan, prévisionnel, pitch, réponse de la banque).\n\n"
            f"Lien : {url_site(request)}/participants\n"
            f"Votre code personnel : {p['code']}\n\n"
            "Connectez-vous avec ce code et votre numéro de téléphone. Attention : l'accès est strictement personnel "
            "et se lie à l'appareil utilisé à la première connexion. Faites-la depuis l'ordinateur ou le téléphone "
            "sur lequel vous travaillerez votre prévisionnel.\n\n"
            "L'équipe ACCOUNT'S")


@router.get('/admin', response_class=HTMLResponse)
def admin(request: Request, ok: str = ''):
    if not os.environ.get('ADMIN_PARTICIPANTS'):
        return PlainTextResponse("Page admin fermée : définir la variable ADMIN_PARTICIPANTS.", 503)
    if not admin_ok(request):
        return tpl.TemplateResponse(request, 'participants_admin_connexion.html', {'erreur': ''})
    liste = db.tous()
    refus = db.refus_par_participant()
    for p in liste:
        msg = message_invitation(request, p)
        p['refus'] = refus.get(p['id'], 0)
        p['wa'] = f"https://wa.me/{p['telephone']}?text={quote(msg)}"
        p['mail'] = f"mailto:{p['email']}?subject={quote('Votre espace participant ACCOUNT’S')}&body={quote(msg)}" if p['email'] else ''
        p['message'] = msg
        p['num'] = attestation.numero(formation(p['formation']), p)
    return tpl.TemplateResponse(request, 'participants_admin.html', {
        'liste': liste, 'journal': db.journal(), 'ok': ok, 'formations': contenu()['formations'],
        'signature': db.lire_fichier('signature') is not None, 'url': url_site(request)})


@router.post('/admin/connexion')
def admin_connexion(request: Request, mot_de_passe: str = Form('')):
    attendu = os.environ.get('ADMIN_PARTICIPANTS') or ''
    if not attendu or not hmac.compare_digest(mot_de_passe.encode(), attendu.encode()):
        db.noter('refus_admin', None, '', **contexte_req(request))
        return tpl.TemplateResponse(request, 'participants_admin_connexion.html', {'erreur': 'Mot de passe incorrect.'}, status_code=401)
    r = RedirectResponse('/participants/admin', 303)
    _cookie(r, C_ADMIN, signer({'adm': 1}, 12 * 3600), 12 * 3600, strict=True)
    return r


@router.get('/admin/deconnexion')
def admin_deconnexion():
    r = RedirectResponse('/participants/admin', 303); r.delete_cookie(C_ADMIN, path='/participants'); return r


ACTIONS = {
    'reinit_appareil': ("Appareil libéré : la prochaine connexion liera l'accès au nouvel appareil.",
                        lambda p: {'appareil': None, 'appareil_info': '', 'appareil_le': None}),
    'reinit_societe': ('Société libérée : la prochaine génération liera le prévisionnel à la nouvelle société.',
                       lambda p: {'societe': None, 'societe_le': None}),
    'bloquer': ('Accès bloqué.', lambda p: {'statut': 'bloque'}),
    'debloquer': ('Accès réactivé.', lambda p: {'statut': 'actif'}),
}


@router.post('/admin/action')
def admin_action(request: Request, pid: int = Form(...), action: str = Form(...), valeur: str = Form('')):
    if not admin_ok(request):
        return RedirectResponse('/participants/admin', 303)
    p = db.par_id(pid)
    if not p:
        return RedirectResponse('/participants/admin', 303)
    if action in ACTIONS:
        msg, f = ACTIONS[action]
        db.modifier(pid, **f(p))
    elif action == 'nouveau_code':
        existants = {db.normaliser_code(x['code']) for x in db.tous()}
        code = db.nouveau_code(formation(p['formation']).get('prefixe_code', 'BP'))
        while db.normaliser_code(code) in existants:
            code = db.nouveau_code()
        db.modifier(pid, code=code, appareil=None, appareil_info='', appareil_le=None)
        msg = "Nouveau code créé (l'ancien ne fonctionne plus, l'appareil est libéré). Pensez à l'envoyer."
    elif action == 'modifier':
        try:
            v = json.loads(valeur or '{}')
        except json.JSONDecodeError:
            v = {}
        champs = {}
        if v.get('civilite') in ('', 'M.', 'Mme'):
            champs['civilite'] = v['civilite']
        if v.get('nom', '').strip():
            champs['nom'] = v['nom'].strip().upper()
        if v.get('telephone', '').strip():
            champs['telephone'] = db.normaliser_tel(v['telephone'])
        if 'email' in v:
            champs['email'] = v['email'].strip().lower()
        if champs:
            db.modifier(pid, **champs)
        msg = 'Fiche mise à jour.'
    else:
        return RedirectResponse('/participants/admin', 303)
    db.noter(f'admin_{action}', pid, '', **contexte_req(request))
    return RedirectResponse(f'/participants/admin?ok={quote(msg)}#p{pid}', 303)


@router.post('/admin/ajouter')
def admin_ajouter(request: Request, lignes: str = Form(''), formation_cle: str = Form('')):
    """Une ligne par participant : NOM ; téléphone ; e-mail (séparateurs ; , ou tabulation)."""
    if not admin_ok(request):
        return RedirectResponse('/participants/admin', 303)
    cle = formation_cle if formation_cle in contenu()['formations'] else formation_par_defaut()
    pref = formation(cle).get('prefixe_code', 'BP')
    connus = {db.chiffres(p['telephone'])[-9:] for p in db.tous()}
    n = 0
    for ligne in lignes.splitlines():
        morceaux = [m.strip() for m in ligne.replace('\t', ';').replace(',', ';').split(';') if m.strip()]
        if len(morceaux) < 2 or len(db.chiffres(morceaux[1])) < 8:
            continue
        if db.chiffres(morceaux[1])[-9:] in connus:
            continue
        db.ajouter(morceaux[0].lstrip('*-• '), morceaux[1], morceaux[2] if len(morceaux) > 2 else '', cle, pref)
        connus.add(db.chiffres(morceaux[1])[-9:]); n += 1
    db.noter('admin_ajout', None, f'{n} participant(s)', **contexte_req(request))
    return RedirectResponse(f"/participants/admin?ok={quote(f'{n} participant(s) ajouté(s).')}", 303)


@router.post('/admin/signature')
async def admin_signature(request: Request, fichier: UploadFile | None = File(None), supprimer: str = Form('')):
    if not admin_ok(request):
        return RedirectResponse('/participants/admin', 303)
    if supprimer:
        db.ecrire_fichier('signature', None); msg = 'Signature retirée des attestations.'
    else:
        contenu_ = await fichier.read() if fichier else b''
        if contenu_[:4] != b'\x89PNG' and contenu_[:2] != b'\xff\xd8':
            return RedirectResponse(f"/participants/admin?ok={quote('Image refusée : PNG ou JPG attendu.')}", 303)
        if len(contenu_) > 2 * 1024 * 1024:
            return RedirectResponse(f"/participants/admin?ok={quote('Image trop lourde (2 Mo maximum).')}", 303)
        db.ecrire_fichier('signature', contenu_); msg = 'Signature et cachet enregistrés.'
    db.noter('admin_signature', None, msg, **contexte_req(request))
    return RedirectResponse(f'/participants/admin?ok={quote(msg)}', 303)


@router.get('/admin/attestation/{pid}')
def admin_attestation(request: Request, pid: int):
    if not admin_ok(request):
        return RedirectResponse('/participants/admin', 303)
    p = db.par_id(pid)
    if not p:
        return RedirectResponse('/participants/admin', 303)
    return _pdf_attestation(request, p)
