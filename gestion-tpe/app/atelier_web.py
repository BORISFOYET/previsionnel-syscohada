"""Écrans de l'option « Atelier ». Le gérant l'active dans Ma société ; sans elle, ces pages n'existent pas pour l'entreprise."""
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select

from . import atelier, db, metier, pilotage
from .main import PAYS, _catalogue, _date, _json, _notifier, aller, contexte, page, tx
from .metier import MODES, ErreurMetier, entier
from .pdf import bon_pdf, etiquettes_pdf, montant, qte, unites

routes = APIRouter()


# ------------------------------------------------------------------ outils
def ouvrir(request, gerant=False):
    from .main import Redirection
    u, soc = contexte(request, gerant=gerant)
    if not soc['atelier']:
        raise Redirection('/societe#atelier' if u['role'] == 'gerant' else u['accueil'])
    return u, soc


def lire(f):
    """Exécute une lecture ; une erreur métier (document introuvable…) devient une redirection."""
    with db.moteur().connect() as cx:
        return f(cx)


def _pdf(contenu, nom):
    return Response(contenu, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="{nom}.pdf"'})


def _stockables(cx, sid, natures=None, sauf=None):
    return [a for a in _catalogue(cx, sid) if a['type'] == 'produit' and not a['est_modele'] and a['id'] != sauf
            and (not natures or a['nature'] in natures)]


def _choix(cat, stocks=None):
    """Articles pour les listes déroulantes des bons (voir _bon.html)."""
    return [{'id': a['id'], 'nom': a['nom'], 'unite': a['unite'], 'unite_achat': a['unite_achat'], 'coef': a['coef_achat'] or 1,
             'prix': a['prix_achat'], 'cout': a['cump'] or a['prix_achat'] or 0, 'code': atelier.code_article(a),
             **({'stock': stocks.get(a['id'], a['stock'])} if stocks is not None else {})} for a in cat]


def _saisies(f):
    return list(zip(f.getlist('art'), f.getlist('q')))


# ------------------------------------------------------------------ achats
@routes.get('/achats', response_class=HTMLResponse)
def achats(request: Request, statut: str = ''):
    u, soc = ouvrir(request)
    filtres = {'a_valider': ('a_valider',), 'attendus': atelier.ACHAT_OUVERT, 'a_payer': None, '': None}
    liste = lire(lambda cx: atelier.liste_achats(cx, soc['id'], filtres.get(statut)))
    if statut == 'a_payer':
        liste = [a for a in liste if a['recu_ttc'] > a['paye']]
    return page(request, 'achats.html', u, soc, achats=liste, statut=statut, STATUTS=atelier.STATUTS_ACHAT)


def _form_achat(request, u, soc, x, init, erreur=''):
    with db.moteur().connect() as cx:
        cat, four = _stockables(cx, soc['id']), atelier.liste_fournisseurs(cx, soc['id'])
        lieux = atelier.lieux_de_vente(cx, soc['id'])
        prix = {}
        for c in atelier.comparer_prix(cx, soc['id']):
            for o in c['offres']:
                prix.setdefault(o['fournisseur_id'], {})[c['article_id']] = o['prix']
    return page(request, 'achat_form.html', u, soc, x=x, fournisseurs=four, lieux=lieux, art_json=_json(_choix(cat)), init_json=_json(init),
                prix_json=_json(prix), erreur=erreur)


@routes.get('/achats/nouveau', response_class=HTMLResponse)
def achat_nouveau(request: Request, fournisseur: int = 0, reappro: int = 0):
    u, soc = ouvrir(request)
    init = []
    if reappro:
        for g in lire(lambda cx: atelier.reapprovisionner(cx, soc['id'])):
            if g['fournisseur_id'] == fournisseur:
                init = [{'art': l['id'], 'q': l['q'], 'prix': l['prix_cmd']} for l in g['lignes']]
    return _form_achat(request, u, soc, {'fournisseur_id': fournisseur}, init)


@routes.post('/achats')
async def achat_enreg(request: Request):
    u, soc = ouvrir(request)
    f = await request.form()
    gerant = u['role'] == 'gerant'
    brutes = list(zip(f.getlist('art'), f.getlist('q'), f.getlist('prix')))
    try:
        with tx() as cx:
            aid, num = atelier.commander(cx, soc['id'], u['id'], entier(f.get('fournisseur_id')), brutes, metier._nombre(f.get('tva')) / 100,
                                         _date(f.get('date_prevue')), entier(f.get('lieu_id')) or None, f.get('note'), valide=gerant)
            a = atelier.achat(cx, soc['id'], aid)
    except ErreurMetier as e:
        return _form_achat(request, u, soc, {**f, 'fournisseur_id': entier(f.get('fournisseur_id')), 'lieu_id': entier(f.get('lieu_id'))},
                           [{'art': entier(x), 'q': q, 'prix': p} for x, q, p in brutes if x], str(e))
    if not gerant:
        _notifier(soc, u, 'demandes', f'Achat à valider : {montant(a["total_ttc"], soc["devise_lib"])}', f'{num} · {a["fournisseur"]["nom"]}', f'/achats/{aid}')
    return aller(f'/achats/{aid}', ok=f'Commande {num} enregistrée.' if gerant else f'Commande {num} envoyée au gérant pour accord.')


@routes.get('/achats/a-commander', response_class=HTMLResponse)
def reappro(request: Request):
    u, soc = ouvrir(request, gerant=True)
    groupes, fabriquer = lire(lambda cx: (atelier.reapprovisionner(cx, soc['id']), atelier.a_fabriquer(cx, soc['id'])))
    return page(request, 'reappro.html', u, soc, groupes=groupes, fabriquer=fabriquer)


@routes.get('/achats/{aid}', response_class=HTMLResponse)
def achat_voir(request: Request, aid: int):
    u, soc = ouvrir(request)
    try:
        with db.moteur().connect() as cx:
            a = atelier.achat(cx, soc['id'], aid)
            rec = atelier.liste_receptions(cx, soc['id'], aid)
            peut = atelier.peut_receptionner(cx, soc, u['id'], a)
            regl = [] if u['role'] != 'gerant' else cx.execute(select(*metier.COLS_TRESO).where(
                db.tresorerie.c.societe_id == soc['id'], db.tresorerie.c.achat_id == aid).order_by(db.tresorerie.c.id)).mappings().all()
            lieu = cx.execute(select(db.lieux.c.nom).where(db.lieux.c.id == a['lieu_id'])).scalar() if a['lieu_id'] else ''
    except ErreurMetier as e:
        return aller('/achats', erreur=str(e))
    return page(request, 'achat.html', u, soc, a=a, receptions=rec, peut=peut, reglements=regl, lieu=lieu, STATUTS=atelier.STATUTS_ACHAT,
                arr=metier.arrondi)


@routes.post('/achats/{aid}/{action}')
async def achat_action(request: Request, aid: int, action: str):
    u, soc = ouvrir(request, gerant=action != 'recevoir')
    f = await request.form()
    cible, ok, erreur = f'/achats/{aid}', '', ''
    try:
        with tx() as cx:
            if action == 'valider':
                atelier.valider_achat(cx, soc['id'], u['id'], aid)
                ok = 'Commande validée : elle peut partir chez le fournisseur.'
            elif action == 'arreter':
                atelier.arreter_achat(cx, soc['id'], u['id'], aid)
                ok = 'Commande arrêtée.'
            elif action == 'recevoir':
                saisies = {int(k[3:]): (v, f.get('ko_' + k[3:])) for k, v in f.items() if k.startswith('ok_') and k[3:].isdigit()}
                num, ecarts = atelier.receptionner(cx, soc, u['id'], aid, saisies, f.get('version'), f.get('note'))
                a = atelier.achat(cx, soc['id'], aid)
                ok, erreur = f'Bon de réception {num} enregistré, le stock est à jour.', ' ; '.join(ecarts)
            elif action == 'payer':
                photo, seuil = metier.controler_photo(f.get('justificatif')), soc['seuil_justificatif'] or 0
                if seuil and entier(f.get('montant')) >= seuil and not photo:
                    raise ErreurMetier(f'Photo du reçu obligatoire à partir de {montant(seuil, soc["devise_lib"])}.')
                a = atelier.payer_achat(cx, soc['id'], u['id'], aid, f.get('montant'), f.get('mode'), photo)
                ok = 'Paiement du fournisseur enregistré.'
                if any(c['id'] == aid for c in pilotage.cumul_achats(cx, soc['id'], date.today(), date.today())):
                    ok += ' À noter : la même personne a commandé, contrôlé la livraison et payé.'
            else:
                raise ErreurMetier('Action inconnue.')
    except ErreurMetier as e:
        return aller(cible, erreur=str(e))
    if action == 'recevoir':
        if erreur:
            _notifier(soc, u, 'ecarts', f'Écart à la réception {num}', f'{a["fournisseur"]["nom"]} · {erreur}'[:200], cible)
            return aller(cible, erreur=f'{num} enregistré avec un écart. {erreur}.')
    elif action == 'payer':
        _notifier(soc, u, 'depenses', f'Fournisseur payé : {montant(entier(f.get("montant")), soc["devise_lib"])}',
                  f'{a["numero"]} · {a["fournisseur"]["nom"]} · {metier.MODES_ENC.get(f.get("mode"), "")}', cible)
    return aller(cible, ok=ok)


@routes.get('/achats/{aid}/pdf')
def achat_pdf(request: Request, aid: int):
    u, soc = ouvrir(request)
    try:
        a = lire(lambda cx: atelier.achat(cx, soc['id'], aid))
    except ErreurMetier as e:
        return aller('/achats', erreur=str(e))
    f = a['fournisseur']
    ht, tva = atelier._montants(a['lignes'], a['tva'])
    return _pdf(bon_pdf(
        soc, 'BON DE COMMANDE FOURNISSEUR', a['numero'], a['date'], ('FOURNISSEUR', f['nom'], [f['adresse'], f['telephone'], f['email']]),
        [('Article', 0, 'g'), ('Quantité', 300, 'd'), ('Prix HT', 400, 'd'), ('Total HT', 515, 'd')],
        [[l['nom'] + (f' ({l["reference"]})' if l['reference'] else ''), unites(l['quantite'], l['unite']), montant(l['prix']),
          montant(metier.arrondi(l['quantite'] * l['prix']))] for l in a['lignes']],
        infos=[f'Livraison souhaitée : {a["date_prevue"]:%d/%m/%Y}' if a['date_prevue'] else ''],
        totaux=[('Total HT', montant(ht))] + ([('TVA', montant(tva))] if tva else []) + [('Total TTC', montant(ht + tva, soc['devise_lib']))],
        note=a['note'], signatures=['Pour l’entreprise', 'Pour le fournisseur'],
        filigrane={'a_valider': 'À VALIDER', 'annulee': 'ANNULÉ'}.get(a['statut'], '')), f'Commande_{a["numero"]}')


@routes.get('/receptions/{rid}/pdf')
def reception_pdf(request: Request, rid: int):
    u, soc = ouvrir(request)
    try:
        with db.moteur().connect() as cx:
            r = atelier._un(cx, db.receptions, soc['id'], rid, 'Bon de réception introuvable.')
            a = atelier.achat(cx, soc['id'], r['achat_id'])
            r = next(x for x in atelier.liste_receptions(cx, soc['id'], a['id']) if x['id'] == rid)
    except ErreurMetier as e:
        return aller('/achats', erreur=str(e))
    return _pdf(bon_pdf(
        soc, 'BON DE RÉCEPTION', r['numero'], r['date'], ('FOURNISSEUR', a['fournisseur']['nom'], [f'Commande {a["numero"]} passée par {a["par"]}']),
        [('Article', 0, 'g'), ('Attendu', 300, 'd'), ('Accepté', 375, 'd'), ('Refusé', 445, 'd'), ('Écart', 515, 'd')],
        [[l['nom'] + (f' ({l["unite"]})' if l['unite'] else ''), qte(l['attendu']), qte(l['recu']), qte(l['refuse']) if l['refuse'] else '',
          qte(l['recu'] - l['attendu']) if abs(l['recu'] - l['attendu']) > 1e-6 else ''] for l in r['lignes']],
        note=r['note'], signatures=[f'Contrôlé par {r["par"] or ""}', 'Livreur']), f'Reception_{r["numero"]}')


# ------------------------------------------------------------------ fournisseurs
@routes.get('/fournisseurs', response_class=HTMLResponse)
def fournisseurs(request: Request):
    u, soc = ouvrir(request, gerant=True)
    liste, prix = lire(lambda cx: (atelier.liste_fournisseurs(cx, soc['id']), atelier.comparer_prix(cx, soc['id'])))
    return page(request, 'fournisseurs.html', u, soc, fournisseurs=liste, comparaison=[c for c in prix if len(c['offres']) > 1 or c['offres'][0]['avant']])


@routes.post('/fournisseurs')
async def fournisseur_enreg(request: Request):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    fid = entier(f.get('id')) or None
    try:
        with tx() as cx:
            nid = atelier.enregistrer_fournisseur(cx, soc['id'], u['id'], f, fid)
    except ErreurMetier as e:
        return aller(f'/fournisseurs/{fid}' if fid else '/fournisseurs', erreur=str(e))
    return aller(f'/fournisseurs/{nid}', ok='Fournisseur enregistré.')


@routes.get('/fournisseurs/{fid}', response_class=HTMLResponse)
def fournisseur(request: Request, fid: int):
    u, soc = ouvrir(request, gerant=True)
    try:
        f, cat = lire(lambda cx: (atelier.fournisseur(cx, soc['id'], fid), _stockables(cx, soc['id'])))
    except ErreurMetier as e:
        return aller('/fournisseurs', erreur=str(e))
    return page(request, 'fournisseur.html', u, soc, f=f, articles=cat, STATUTS=atelier.STATUTS_ACHAT)


@routes.post('/fournisseurs/{fid}/prix')
async def fournisseur_prix(request: Request, fid: int):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            atelier.noter_prix(cx, soc['id'], fid, f.get('article_id'), f.get('prix'))
    except ErreurMetier as e:
        return aller(f'/fournisseurs/{fid}', erreur=str(e))
    return aller(f'/fournisseurs/{fid}', ok='Prix enregistré.')


# ------------------------------------------------------------------ fabrication
@routes.get('/fabrication', response_class=HTMLResponse)
def fabrication(request: Request, statut: str = 'ouverts'):
    u, soc = ouvrir(request)
    filtres = {'ouverts': atelier.ORDRE_OUVERT, 'termine': ('termine',), 'annule': ('annule',)}
    ordres = lire(lambda cx: atelier.liste_ordres(cx, soc['id'], filtres.get(statut, atelier.ORDRE_OUVERT)))
    return page(request, 'fabrication.html', u, soc, ordres=ordres, statut=statut, STATUTS=atelier.STATUTS_ORDRE)


def _form_ordre(request, u, soc, x, init, erreur=''):
    with db.moteur().connect() as cx:
        produits = _stockables(cx, soc['id'], metier.NATURES_VENTE)
        artisans = atelier.charge_atelier(cx, soc['id'], date.today(), date.today())
        lieux = atelier.lieux_de_vente(cx, soc['id'])
        modeles = {}
        for a in produits:
            f = atelier.fiche(cx, soc['id'], a, soc['cout_horaire'])
            if f:
                modeles[a['id']] = [{'art': l['id'], 'q': l['q']} for l in f['lignes']]
        matieres = [a for a in _stockables(cx, soc['id'])]
        commande = {}
        if x.get('document_id'):
            try:
                commande, _ = metier._commande(cx, soc['id'], x['document_id'])
            except ErreurMetier:
                x['document_id'] = None
    produits.sort(key=lambda a: (a['id'] not in modeles, a['nom'].lower()))
    if 'lieu_id' not in x:
        x['lieu_id'] = next((l['id'] for l in lieux if l['type'] == 'atelier'), 0)
    return page(request, 'ordre_form.html', u, soc, x=x, produits=produits, artisans=artisans, lieux=lieux, commande=commande,
                art_json=_json(_choix(matieres, {})), init_json=_json(init), modeles_json=_json(modeles), erreur=erreur)


@routes.get('/fabrication/nouveau', response_class=HTMLResponse)
def ordre_nouveau(request: Request, article: int = 0, commande: int = 0, q: str = ''):
    u, soc = ouvrir(request, gerant=True)
    x = {'article_id': article, 'document_id': commande or None, 'quantite': q or 1}
    if commande:
        try:
            x['date_limite'] = lire(lambda cx: metier.document(cx, soc['id'], commande))[0]['echeance']
        except ErreurMetier as e:
            return aller('/fabrication', erreur=str(e))
    return _form_ordre(request, u, soc, x, [])


@routes.post('/fabrication')
async def ordre_enreg(request: Request):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            oid, num = atelier.creer_ordre(
                cx, soc['id'], u['id'], entier(f.get('article_id')), f.get('quantite'), _saisies(f), entier(f.get('artisan_id')) or None,
                _date(f.get('date_limite')), entier(f.get('document_id')) or None, entier(f.get('lieu_id')) or None,
                entier(f.get('lieu_entree_id')) or None, f.get('note'), soc['cout_horaire'])
            if f.get('lancer') == '1':
                atelier.lancer_ordre(cx, soc['id'], u['id'], oid)
    except ErreurMetier as e:
        x = {**f, **{k: entier(f.get(k)) for k in ('article_id', 'artisan_id', 'document_id', 'lieu_id', 'lieu_entree_id')}}
        return _form_ordre(request, u, soc, x, [{'art': entier(a), 'q': q} for a, q in _saisies(f) if a], str(e))
    return aller(f'/fabrication/{oid}', ok=f'Ordre {num} ' + ('lancé : les matières sont sorties du stock.' if f.get('lancer') == '1' else 'enregistré.'))


@routes.get('/fabrication/equipe', response_class=HTMLResponse)
def artisans(request: Request):
    u, soc = ouvrir(request, gerant=True)
    debut, fin = metier.periode_mois(f'{date.today():%Y-%m}')
    return page(request, 'artisans.html', u, soc, artisans=lire(lambda cx: atelier.charge_atelier(cx, soc['id'], debut, fin)))


@routes.post('/fabrication/equipe')
async def artisan_enreg(request: Request):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            if f.get('retirer') == '1':
                atelier.retirer_artisan(cx, soc['id'], u['id'], entier(f.get('id')))
            else:
                atelier.enregistrer_artisan(cx, soc['id'], u['id'], f, entier(f.get('id')) or None)
    except ErreurMetier as e:
        return aller('/fabrication/equipe', erreur=str(e))
    return aller('/fabrication/equipe', ok='Équipe de l’atelier mise à jour.')


@routes.get('/fabrication/{oid}', response_class=HTMLResponse)
def ordre_voir(request: Request, oid: int):
    u, soc = ouvrir(request)
    try:
        with db.moteur().connect() as cx:
            o = atelier.ordre(cx, soc['id'], oid)
            artisans = [a for a in atelier.charge_atelier(cx, soc['id'], date.today(), date.today())]
    except ErreurMetier as e:
        return aller('/fabrication', erreur=str(e))
    return page(request, 'ordre.html', u, soc, o=o, artisans=artisans, STATUTS=atelier.STATUTS_ORDRE)


@routes.post('/fabrication/{oid}/{action}')
async def ordre_action(request: Request, oid: int, action: str):
    u, soc = ouvrir(request, gerant=action not in ('lancer', 'terminer'))
    f = await request.form()
    cible = f'/fabrication/{oid}'
    try:
        with tx() as cx:
            if action == 'lancer':
                atelier.lancer_ordre(cx, soc['id'], u['id'], oid)
                ok = 'Fabrication lancée : les matières sont sorties du stock.'
            elif action == 'terminer':
                reels = {int(k[2:]): (v, f.get('c_' + k[2:])) for k, v in f.items() if k.startswith('u_') and k[2:].isdigit()}
                o = atelier.terminer_ordre(cx, soc['id'], u['id'], oid, f.get('produit'), f.get('rebuts'), reels)
                ok = 'Fabrication terminée : les pièces sont entrées en stock.'
            elif action == 'annuler':
                atelier.annuler_ordre(cx, soc['id'], u['id'], oid)
                ok = 'Fabrication annulée.'
            elif action == 'confier':
                atelier.confier_ordre(cx, soc['id'], u['id'], oid, entier(f.get('artisan_id')), _date(f.get('date_limite')))
                ok = 'Fabrication mise à jour.'
            else:
                raise ErreurMetier('Action inconnue.')
    except ErreurMetier as e:
        return aller(cible, erreur=str(e))
    if action == 'terminer' and metier._nombre(f.get('rebuts')) > 0:
        _notifier(soc, u, 'ecarts', f'Rebuts sur {o["numero"]}', f'{qte(metier._nombre(f.get("rebuts")))} pièce(s) de {o["article"]["nom"]}', cible)
    return aller(cible, ok=ok)


@routes.get('/fabrication/{oid}/pdf')
def ordre_pdf(request: Request, oid: int):
    u, soc = ouvrir(request)
    try:
        o = lire(lambda cx: atelier.ordre(cx, soc['id'], oid))
    except ErreurMetier as e:
        return aller('/fabrication', erreur=str(e))
    c = o['commande']
    return _pdf(bon_pdf(
        soc, 'ORDRE DE FABRICATION', o['numero'], o['date'],
        ('À FABRIQUER', f'{qte(o["quantite"])} × {o["article"]["nom"]}', [f'Confié à {o["artisan"]}' if o['artisan'] else '',
                                                                         f'Pour {c["client_nom"]}, commande {c["numero"]}' if c else 'Pour le stock']),
        [('Matière', 0, 'g'), ('Prévu', 330, 'd'), ('Utilisé', 420, 'd'), ('Chutes', 515, 'd')],
        [[l['nom'], unites(l['prevu'], l['unite']), qte(l['utilise']) if o['statut'] == 'termine' else '............',
          qte(l['chutes']) if o['statut'] == 'termine' else '............'] for l in o['lignes']],
        infos=[f'À finir pour le {o["date_limite"]:%d/%m/%Y}' if o['date_limite'] else ''],
        note='\n'.join(x for x in [o['note'], f'Mesures et consignes : {c["note"]}' if c and c['note'] else ''] if x),
        signatures=['Remis par', 'Couturier ou artisan'], filigrane='ANNULÉ' if o['statut'] == 'annule' else ''), f'Fabrication_{o["numero"]}')


# ------------------------------------------------------------------ modèles et coûts
@routes.get('/modeles', response_class=HTMLResponse)
def modeles(request: Request):
    u, soc = ouvrir(request, gerant=True)
    with db.moteur().connect() as cx:
        liste = atelier.liste_modeles(cx, soc['id'], soc['cout_horaire'])
        deja = {m['id'] for m in liste}
        autres = [a for a in _catalogue(cx, soc['id']) if a['type'] == 'produit' and a['nature'] in metier.NATURES_VENTE and not a['modele_id']
                  and a['id'] not in deja]
    return page(request, 'modeles.html', u, soc, modeles=liste, autres=autres)


@routes.get('/modeles/fiche')
def modele_choisi(request: Request, article: int = 0):
    ouvrir(request, gerant=True)
    return aller(f'/modeles/{article}')


def _form_fiche(request, u, soc, aid, init=None, x=None, erreur=''):
    try:
        with db.moteur().connect() as cx:
            a = metier.article(cx, soc['id'], aid)
            f = atelier.fiche(cx, soc['id'], a, soc['cout_horaire'])
            matieres = [m for m in _stockables(cx, soc['id'], sauf=aid) if m['modele_id'] != aid]
    except ErreurMetier as e:
        return aller('/modeles', erreur=str(e))
    matieres.sort(key=lambda m: (m['nature'] not in ('matiere', 'emballage'), m['nom'].lower()))
    init = init if init is not None else [{'art': l['id'], 'q': l['q']} for l in f['lignes']] if f else []
    return page(request, 'modele.html', u, soc, a=a, f=f, x=x or f or {}, art_json=_json(_choix(matieres)), init_json=_json(init), erreur=erreur)


@routes.get('/modeles/{aid}', response_class=HTMLResponse)
def modele(request: Request, aid: int):
    u, soc = ouvrir(request, gerant=True)
    return _form_fiche(request, u, soc, aid)


@routes.post('/modeles/{aid}')
async def modele_enreg(request: Request, aid: int):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            atelier.enregistrer_fiche(cx, soc['id'], u['id'], aid, _saisies(f), f.get('minutes'), f.get('main_oeuvre'), f.get('autres'), f.get('note'))
    except ErreurMetier as e:
        return _form_fiche(request, u, soc, aid, [{'art': entier(a), 'q': q} for a, q in _saisies(f) if a], dict(f), str(e))
    return aller(f'/modeles/{aid}', ok='Fiche technique enregistrée.')


# ------------------------------------------------------------------ lieux, transferts, dépôt-vente
@routes.get('/lieux', response_class=HTMLResponse)
def lieux(request: Request):
    u, soc = ouvrir(request)
    with db.moteur().connect() as cx:
        liste = atelier.liste_lieux(cx, soc['id'])
        for l in liste:
            c = atelier.contenu_lieu(cx, soc['id'], l)
            l.update(pieces=sum(a['quantite'] for a in c if a['nature'] in metier.NATURES_VENTE), references=len(c), valeur=sum(a['valeur'] for a in c))
            if l['type'] == 'depot':
                l['du'] = sum(metier.reste_du(d) for d in atelier.factures_depot(cx, soc['id'], l['id']))
        trans = atelier.liste_transferts(cx, soc['id'])
    return page(request, 'lieux.html', u, soc, lieux=liste, transferts=trans, TYPES=atelier.TYPES_LIEU)


@routes.post('/lieux')
async def lieu_enreg(request: Request):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    lid = entier(f.get('id')) or None
    try:
        with tx() as cx:
            if f.get('fermer') == '1':
                atelier.fermer_lieu(cx, soc['id'], u['id'], lid)
                return_url, ok = '/lieux', 'Lieu fermé.'
            else:
                return_url, ok = f'/lieux/{atelier.enregistrer_lieu(cx, soc["id"], u["id"], f, lid)}', 'Lieu enregistré.'
    except ErreurMetier as e:
        return aller(f'/lieux/{lid}' if lid else '/lieux', erreur=str(e))
    return aller(return_url, ok=ok)


@routes.get('/lieux/{lid}', response_class=HTMLResponse)
def lieu(request: Request, lid: int):
    u, soc = ouvrir(request)
    try:
        with db.moteur().connect() as cx:
            l = atelier._un(cx, db.lieux, soc['id'], lid, 'Lieu introuvable.')
            contenu = atelier.contenu_lieu(cx, soc['id'], l)
            factures = atelier.factures_depot(cx, soc['id'], lid) if l['type'] == 'depot' else []
            trans = atelier.liste_transferts(cx, soc['id'], lid)
    except ErreurMetier as e:
        return aller('/lieux', erreur=str(e))
    return page(request, 'lieu.html', u, soc, l=l, contenu=contenu, factures=factures, transferts=trans, TYPES=atelier.TYPES_LIEU)


@routes.post('/lieux/{lid}/ventes')
async def lieu_ventes(request: Request, lid: int):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            fid = atelier.ventes_depot(cx, soc['id'], u['id'], lid, [(k[2:], v) for k, v in f.items() if k.startswith('v_')])
            doc, _ = metier.document(cx, soc['id'], fid)
    except ErreurMetier as e:
        return aller(f'/lieux/{lid}', erreur=str(e))
    return aller(f'/documents/{fid}', ok=f'Ventes du partenaire enregistrées : il vous doit {montant(doc["total_ttc"], soc["devise_lib"])}. '
                                         'Encaissez ici quand il reverse l’argent.')


def _form_transfert(request, u, soc, x, init, erreur=''):
    with db.moteur().connect() as cx:
        lieux = atelier.liste_lieux(cx, soc['id'])
        cat = _stockables(cx, soc['id'])
        stocks = {l['id']: {a['id']: a['quantite'] for a in atelier.contenu_lieu(cx, soc['id'], l)} for l in lieux}
    return page(request, 'transfert_form.html', u, soc, x=x, lieux=lieux, art_json=_json(_choix(cat)), init_json=_json(init), stocks_json=_json(stocks),
                erreur=erreur)


@routes.get('/transferts/nouveau', response_class=HTMLResponse)
def transfert_nouveau(request: Request, de: int = 0, vers: int = 0, article: int = 0):
    u, soc = ouvrir(request)
    return _form_transfert(request, u, soc, {'de_id': de, 'vers_id': vers}, [{'art': article, 'q': 1}] if article else [])


@routes.post('/transferts')
async def transfert_enreg(request: Request):
    u, soc = ouvrir(request)
    f = await request.form()
    try:
        with tx() as cx:
            tid, num = atelier.transferer(cx, soc['id'], u['id'], f.get('de_id'), f.get('vers_id'), _saisies(f), f.get('note'))
    except ErreurMetier as e:
        return _form_transfert(request, u, soc, {'de_id': entier(f.get('de_id')), 'vers_id': entier(f.get('vers_id')), 'note': f.get('note')},
                               [{'art': entier(a), 'q': q} for a, q in _saisies(f) if a], str(e))
    return aller('/lieux', ok=f'Transfert {num} enregistré : imprimez le bon ci-dessous pour accompagner les articles.')


@routes.get('/transferts/{tid}/pdf')
def transfert_pdf(request: Request, tid: int):
    u, soc = ouvrir(request)
    try:
        t = lire(lambda cx: atelier.transfert(cx, soc['id'], tid))
    except ErreurMetier as e:
        return aller('/lieux', erreur=str(e))
    depot = t['vers']['type'] == 'depot'
    cols = [('Article', 0, 'g'), ('Quantité', 330 if depot else 515, 'd')] + ([('Prix de vente TTC', 430, 'd'), ('Total TTC', 515, 'd')] if depot else [])
    lignes, total = [], 0
    for l in t['lignes']:
        pv = metier.prix_courant(l)
        ttc = pv + metier.arrondi(pv * l['tva'])
        total += round(ttc * l['quantite'])
        lignes.append([l['nom'] + (f' ({l["reference"]})' if l['reference'] else ''), unites(l['quantite'], l['unite'])]
                      + ([montant(ttc), montant(ttc * l['quantite'])] if depot else []))
    com = t['vers']['commission']
    note = [t['note'], f'Marchandise confiée en dépôt-vente : elle reste la propriété de {soc["raison_sociale"]} jusqu’à sa vente. '
                       f'Commission du partenaire : {qte(com)} % du prix de vente.' if depot else '']
    return _pdf(bon_pdf(
        soc, 'LISTE DE COLISAGE' if depot else 'BON DE TRANSFERT', t['numero'], t['date'],
        ('DESTINATION', t['vers']['nom'], [t['vers']['responsable'], t['vers']['telephone']]), cols, lignes,
        infos=[f'Départ : {t["de"]["nom"]}', f'Préparé par {t["par"]}' if t['par'] else ''],
        totaux=[('Valeur confiée TTC', montant(total, soc['devise_lib']))] if depot else [], note='\n'.join(x for x in note if x),
        signatures=['Remis par', 'Reçu par']), f'Transfert_{t["numero"]}')


# ------------------------------------------------------------------ articles : fiche complète, variantes, soldes, étiquettes
@routes.get('/articles/{aid}', response_class=HTMLResponse)
def article(request: Request, aid: int):
    u, soc = ouvrir(request, gerant=True)
    try:
        with db.moteur().connect() as cx:
            a = metier.article(cx, soc['id'], aid)
            variantes = [v for v in _catalogue(cx, soc['id']) if v['modele_id'] == aid]
            modele = metier.article(cx, soc['id'], a['modele_id']) if a['modele_id'] else None
            f = atelier.fiche(cx, soc['id'], a, soc['cout_horaire'])
    except ErreurMetier as e:
        return aller('/articles', erreur=str(e))
    return page(request, 'article.html', u, soc, a=a, variantes=variantes, modele=modele, f=f)


@routes.post('/articles/{aid}/variantes')
async def article_variantes(request: Request, aid: int):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            n = atelier.creer_variantes(cx, soc['id'], u['id'], aid, f.get('tailles'), f.get('couleurs'))
    except ErreurMetier as e:
        return aller(f'/articles/{aid}', erreur=str(e))
    return aller(f'/articles/{aid}', ok=f'{n} variante{"s" if n > 1 else ""} créée{"s" if n > 1 else ""}. Entrez maintenant leur stock.')


@routes.post('/articles/{aid}/solde')
async def article_solde(request: Request, aid: int):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    cible = '/stocks/ancien' if f.get('retour') == 'ancien' else f'/articles/{aid}'
    try:
        with tx() as cx:
            a, prix = atelier.solder(cx, soc['id'], u['id'], aid, f.get('prix'), _date(f.get('fin')))
    except ErreurMetier as e:
        return aller(cible, erreur=str(e))
    return aller(cible, ok=f'« {a["nom"]} » en solde à {montant(prix)} HT : le nouveau prix s’applique dès maintenant.' if prix
                 else f'Solde arrêtée : « {a["nom"]} » reprend son prix normal.')


@routes.get('/stocks/ancien', response_class=HTMLResponse)
def stock_ancien(request: Request):
    u, soc = ouvrir(request, gerant=True)
    with db.moteur().connect() as cx:
        vieux, tot = atelier.anciennete(cx, soc['id'])
        defect = next((l for l in atelier.liste_lieux(cx, soc['id'], ('defectueux',))), None)
        contenu = atelier.contenu_lieu(cx, soc['id'], defect) if defect else []
        lieux = atelier.liste_lieux(cx, soc['id'])
        cat = _stockables(cx, soc['id'])
    return page(request, 'stock_ancien.html', u, soc, vieux=vieux, tot=tot, defect=defect, contenu=contenu, lieux=lieux, articles=cat)


@routes.post('/stocks/perte')
async def stock_perte(request: Request):
    u, soc = ouvrir(request, gerant=True)
    f = await request.form()
    try:
        with tx() as cx:
            atelier.declarer_perte(cx, soc['id'], u['id'], entier(f.get('article_id')), f.get('quantite'), f.get('motif'), entier(f.get('lieu_id')) or None)
    except ErreurMetier as e:
        return aller('/stocks/ancien', erreur=str(e))
    return aller('/stocks/ancien', ok='Perte enregistrée : elle apparaît dans les contrôles du mois.')


@routes.get('/stocks/etiquettes', response_class=HTMLResponse)
def etiquettes(request: Request, article: int = 0):
    u, soc = ouvrir(request)
    cat = [a for a in lire(lambda cx: _catalogue(cx, soc['id'], vente=True)) if not article or article in (a['id'], a['modele_id'])]
    return page(request, 'etiquettes.html', u, soc, articles=cat, seul=article)


@routes.post('/stocks/etiquettes')
async def etiquettes_imprimer(request: Request):
    u, soc = ouvrir(request)
    f = await request.form()
    cat = {a['id']: a for a in lire(lambda cx: _catalogue(cx, soc['id'], vente=True))}
    lot = []
    for k, v in f.items():
        a, n = cat.get(entier(k[2:])) if k.startswith('n_') else None, entier(v)
        if a and n > 0:
            ttc = a['prix_vente'] + metier.arrondi(a['prix_vente'] * a['tva'])
            lot += [{'nom': a['nom'], 'code': atelier.code_article(a), 'prix': montant(ttc, soc['devise_lib']) if f.get('prix') == '1' else ''}] * min(n, 500)
    if not lot:
        return aller('/stocks/etiquettes', erreur='Indiquez combien d’étiquettes imprimer.')
    return _pdf(etiquettes_pdf(soc, lot[:1000]), 'Etiquettes')
