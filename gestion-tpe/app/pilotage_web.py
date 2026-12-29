"""Écrans de pilotage, réservés au gérant : créances, budget, paie, immobilisations, organisation."""
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from . import atelier, db, metier, modeles_docs, pilotage
from .atelier_web import _pdf, lire
from .main import _date, _mois, _notifier, aller, contexte, page, tx
from .metier import MODES, ErreurMetier, entier
from .pdf import bon_pdf, montant, tableau_pdf, texte_pdf

routes = APIRouter()


def _agir(f, cible, message):
    """Exécute une écriture ; une erreur métier annule tout et revient sur la page avec l'explication."""
    try:
        with tx() as cx:
            r = f(cx)
    except ErreurMetier as e:
        return aller(cible, erreur=str(e))
    return aller(cible, ok=message(r) if callable(message) else message)


def _preuve(soc, f, valeur):
    photo, seuil = metier.controler_photo(f.get('justificatif')), soc['seuil_justificatif'] or 0
    if seuil and valeur >= seuil and not photo:
        raise ErreurMetier(f'Photo de la preuve obligatoire à partir de {montant(seuil, soc["devise_lib"])} : reçu signé ou capture Mobile Money.')
    return photo


# ------------------------------------------------------------------ créances
@routes.get('/creances', response_class=HTMLResponse)
def creances(request: Request):
    u, soc = contexte(request, gerant=True)
    return page(request, 'creances.html', u, soc, c=lire(lambda cx: pilotage.creances(cx, soc['id'])))


@routes.get('/creances/{cid}', response_class=HTMLResponse)
def creance(request: Request, cid: int):
    u, soc = contexte(request, gerant=True)
    try:
        with db.moteur().connect() as cx:
            c, histo = pilotage.creance_client(cx, soc['id'], cid), pilotage.historique_relances(cx, soc['id'], cid)
    except ErreurMetier as e:
        return aller('/creances', erreur=str(e))
    if not c:
        return aller('/creances', ok='Ce client ne doit plus rien.')
    return page(request, 'creance.html', u, soc, c=c, histo=histo, message=pilotage.message_relance(soc, c, bool(histo)),
                numero=pilotage.numero_whatsapp(c['telephone'], soc['pays']))


@routes.post('/creances/{cid}/relancer')
async def relancer(request: Request, cid: int):
    u, soc = contexte(request, gerant=True)
    message = ((await request.form()).get('message') or '').strip()[:1000]
    if not message:
        return aller(f'/creances/{cid}', erreur='Le message est vide.')
    try:
        with tx() as cx:
            c = pilotage.enregistrer_relance(cx, soc['id'], u['id'], cid, message)
    except ErreurMetier as e:
        return aller(f'/creances/{cid}', erreur=str(e))
    return RedirectResponse(f'https://wa.me/{pilotage.numero_whatsapp(c["telephone"], soc["pays"])}?text={quote(message)}', 303)


@routes.post('/creances/{cid}/promesse')
async def promesse(request: Request, cid: int):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    d = _date(f.get('promesse'))
    if not d or d < date.today():
        return aller(f'/creances/{cid}', erreur='Indiquez la date promise par le client, à partir d’aujourd’hui.')
    return _agir(lambda cx: pilotage.enregistrer_relance(cx, soc['id'], u['id'], cid, f.get('note'), d), f'/creances/{cid}',
                 f'Promesse de paiement notée pour le {d:%d/%m/%Y}.')


# ------------------------------------------------------------------ budget
def _annee(v):
    v = entier(v)
    return v if 2000 <= v <= 2100 else date.today().year


@routes.get('/budget', response_class=HTMLResponse)
def budget(request: Request, mois: str = ''):
    u, soc = contexte(request, gerant=True)
    mois = _mois(mois)
    b = lire(lambda cx: pilotage.budget_mois(cx, soc['id'], mois))
    return page(request, 'budget.html', u, soc, b=b, mois=mois, nom_mois=pilotage.nom_mois(mois), mois_options=metier.options_mois(mois))


@routes.get('/budget/saisie', response_class=HTMLResponse)
def budget_saisie(request: Request, annee: str = '', rubrique: str = 'ca'):
    u, soc = contexte(request, gerant=True)
    a = _annee(annee)
    rubrique = rubrique if rubrique in pilotage.RUBRIQUES_BUDGET else 'ca'
    prevu = lire(lambda cx: pilotage.budget_annee(cx, soc['id'], a))
    return page(request, 'budget_saisie.html', u, soc, annee=a, rubrique=rubrique, prevu=prevu, RUBRIQUES=pilotage.RUBRIQUES_BUDGET,
                valeurs=prevu.get(rubrique, [0] * 12), MOIS=metier.MOIS_FR)


@routes.post('/budget/saisie')
async def budget_enreg(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    a, r = entier(f.get('annee')), f.get('rubrique') or ''
    codes = list(pilotage.RUBRIQUES_BUDGET)
    suivante = codes[codes.index(r) + 1] if r in codes[:-1] else r
    cible = f'/budget/saisie?annee={a}&rubrique={suivante if f.get("suite") else r}'
    return _agir(lambda cx: pilotage.enregistrer_budget(cx, soc['id'], u['id'], a, r, f.getlist('m')), cible,
                 f'{pilotage.RUBRIQUES_BUDGET.get(r, "")} : budget {a} enregistré.')


@routes.post('/budget/reprendre')
async def budget_reprendre(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    a = _annee(f.get('annee'))
    return _agir(lambda cx: pilotage.reprendre_budget(cx, soc['id'], u['id'], a, metier._nombre(f.get('hausse'))),
                 f'/budget/saisie?annee={a}', lambda n: f'{n} rubrique{"s" if n > 1 else ""} remplie{"s" if n > 1 else ""} à partir de {a - 1}. Ajustez les montants.')


# ------------------------------------------------------------------ paie
@routes.get('/paie', response_class=HTMLResponse)
def paie(request: Request, mois: str = ''):
    u, soc = contexte(request, gerant=True)
    mois = min(_mois(mois), date.today().strftime('%Y-%m'))
    e = lire(lambda cx: pilotage.etat_paie(cx, soc['id'], mois))
    return page(request, 'paie.html', u, soc, e=e, mois=mois, nom_mois=pilotage.nom_mois(mois), mois_options=metier.options_mois(mois))


@routes.post('/paie')
async def paie_preparer(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    mois = _mois(f.get('mois'))
    champs = ('salaire', 'primes', 'retenues', 'avances', 'note')
    saisies = {int(p): {k: f.get(f'{k}_{p}') for k in champs} for p in f.getlist('pid') if p.isdigit()}
    return _agir(lambda cx: pilotage.preparer_paie(cx, soc['id'], u['id'], mois, saisies), f'/paie?mois={mois}',
                 'État de paie enregistré. Payez chaque personne, puis faites signer l’état.')


@routes.get('/paie/etat')
def paie_pdf(request: Request, mois: str = ''):
    u, soc = contexte(request, gerant=True)
    mois = _mois(mois)
    e = lire(lambda cx: pilotage.etat_paie(cx, soc['id'], mois))
    lignes = [l for l in e['lignes'] if l['id']]
    if not lignes:
        return aller(f'/paie?mois={mois}', erreur='Enregistrez d’abord l’état de paie.')
    t = {k: sum(l[k] for l in lignes) for k in e['total']}
    cols = [('Nom et poste', 170, 'g'), ('Salaire', 72, 'd'), ('Primes', 62, 'd'), ('Retenues', 62, 'd'), ('Avance reprise', 66, 'd'),
            ('Net à payer', 76, 'd'), ('Déjà payé', 72, 'd'), ('Signature à la réception', 180, 'g')]
    sommes = ('salaire', 'primes', 'retenues', 'avances', 'net', 'paye')
    return _pdf(tableau_pdf(soc, f'État de paie, {pilotage.nom_mois(mois)}', f'{soc["raison_sociale"]} · montants en {soc["devise_lib"]} · édité le {date.today():%d/%m/%Y}', cols,
                            [[l['nom'] + (f', {l["poste"]}' if l['poste'] else '')] + [montant(l[k]) if l[k] or k in ('salaire', 'net') else '' for k in sommes] + [''] for l in lignes],
                            ['Total'] + [montant(t[k]) for k in sommes] + [''],
                            note='Chaque employé signe après avoir reçu son salaire. Ce document prouve le paiement ; il ne remplace ni le bulletin de paie ni les déclarations sociales et fiscales.',
                            signatures=['Préparé par', 'Approuvé et payé par'], hauteur=34), f'etat-de-paie-{mois}')


@routes.get('/paie/personnel', response_class=HTMLResponse)
def personnel(request: Request, id: int = 0):
    u, soc = contexte(request, gerant=True)
    liste = lire(lambda cx: pilotage.liste_personnel(cx, soc['id']))
    return page(request, 'personnel.html', u, soc, personnel=liste, p=next((p for p in liste if p['id'] == id), None))


@routes.post('/paie/personnel')
async def personnel_enreg(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    pid = entier(f.get('id'))
    vals = {'nom': (f.get('nom') or '').strip()[:120], 'poste': (f.get('poste') or '').strip()[:80], 'telephone': (f.get('telephone') or '').strip()[:60],
            'date_entree': _date(f.get('date_entree')), 'salaire': entier(f.get('salaire')), 'mode': f.get('mode') or 'especes'}
    return _agir(lambda cx: pilotage.enregistrer_personnel(cx, soc['id'], u['id'], vals, pid or None), '/paie/personnel', f'{vals["nom"]} : fiche enregistrée.')


@routes.post('/paie/personnel/{pid}/{action}')
async def personnel_action(request: Request, pid: int, action: str):
    u, soc = contexte(request, gerant=True)
    if action in ('depart', 'retour'):
        return _agir(lambda cx: pilotage.quitter_personnel(cx, soc['id'], u['id'], pid, action == 'retour'), '/paie/personnel', 'Modification enregistrée.')
    if action != 'avance':
        return aller('/paie/personnel', erreur='Action inconnue.')
    f = await request.form()
    valeur = entier(f.get('montant'))
    try:
        photo = _preuve(soc, f, valeur)
        with tx() as cx:
            p = pilotage.verser_avance(cx, soc['id'], u['id'], pid, valeur, f.get('mode'), f.get('motif'), photo)
    except ErreurMetier as e:
        return aller(f'/paie/personnel?id={pid}', erreur=str(e))
    _notifier(soc, u, 'depenses', f'Avance sur salaire : {montant(valeur, soc["devise_lib"])}', p['nom'], '/paie/personnel')
    return aller('/paie/personnel', ok=f'Avance de {montant(valeur, soc["devise_lib"])} enregistrée. Elle sera proposée en déduction du prochain salaire de {p["nom"]}.')


@routes.get('/paie/{paie_id}', response_class=HTMLResponse)
def paie_fiche(request: Request, paie_id: int):
    u, soc = contexte(request, gerant=True)
    try:
        x = lire(lambda cx: pilotage.paie(cx, soc['id'], paie_id))
    except ErreurMetier as e:
        return aller('/paie', erreur=str(e))
    return page(request, 'paie_fiche.html', u, soc, x=x, nom_mois=pilotage.nom_mois(x['mois']))


@routes.post('/paie/{paie_id}/payer')
async def paie_payer(request: Request, paie_id: int):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    valeur = entier(f.get('montant'))
    try:
        photo = _preuve(soc, f, valeur)
        with tx() as cx:
            x = pilotage.payer_paie(cx, soc['id'], u['id'], paie_id, valeur, f.get('mode'), f.get('reference'), photo)
    except ErreurMetier as e:
        return aller(f'/paie/{paie_id}', erreur=str(e))
    _notifier(soc, u, 'depenses', f'Salaire payé : {montant(valeur, soc["devise_lib"])}', f'{x["nom"]} · {pilotage.nom_mois(x["mois"])}', f'/paie/{paie_id}')
    return aller(f'/paie?mois={x["mois"]}', ok=f'Salaire de {x["nom"]} : {montant(valeur, soc["devise_lib"])} payés.')


@routes.get('/paie/{paie_id}/pdf')
def paie_recu(request: Request, paie_id: int):
    u, soc = contexte(request, gerant=True)
    try:
        x = lire(lambda cx: pilotage.paie(cx, soc['id'], paie_id))
    except ErreurMetier as e:
        return aller('/paie', erreur=str(e))
    dev = soc['devise_lib']
    lignes = [['Salaire convenu', montant(x['salaire'])]] + [[l, s + montant(x[k])] for l, k, s in
                                                             (('Primes', 'primes', '+ '), ('Retenues', 'retenues', '- '), ('Avance reprise', 'avances', '- ')) if x[k]]
    regl = [f'Payé le {r["date"]:%d/%m/%Y} : {montant(r["montant"], dev)}, {metier.MODES_ENC[r["mode"]]}, pièce {r["numero"]}'
            + (', réf. ' + r['libelle'].split(' · réf. ')[1] if ' · réf. ' in r['libelle'] else '') for r in x['reglements'] if not r['annule']]
    note = '\n'.join([x['note']] * bool(x['note']) + regl + ([f'Avance restant à reprendre : {montant(x["avance_restante"], dev)}'] if x['avance_restante'] > 0 else [])
                     + ['Ce reçu prouve le paiement. Il ne remplace pas le bulletin de paie.'])
    return _pdf(bon_pdf(soc, 'REÇU DE SALAIRE', f'{x["mois"]}-{x["id"]:03d}', date.today(), ('Employé', x['nom'], [x['poste'], x['telephone']]),
                        [('Élément', 0, 'g'), (f'Montant ({dev})', 512, 'd')], lignes, [pilotage.nom_mois(x['mois']).capitalize()],
                        [('Déjà payé', montant(x['paye'], dev)), ('Net à payer', montant(x['net'], dev))] if x['paye'] and x['paye'] < x['net'] else [('Net à payer', montant(x['net'], dev))],
                        note, ['L’employé, reçu la somme', 'Le gérant']), f'recu-salaire-{x["mois"]}-{x["id"]}')


# ------------------------------------------------------------------ immobilisations
@routes.get('/immobilisations', response_class=HTMLResponse)
def immobilisations(request: Request, depense: int = 0, nouveau: str = ''):
    u, soc = contexte(request, gerant=True)
    with db.moteur().connect() as cx:
        liste, attente = pilotage.liste_immobilisations(cx, soc['id']), pilotage.a_immobiliser(cx, soc['id'])
        lieux = [l['nom'] for l in atelier.liste_lieux(cx, soc['id'])] if soc['atelier'] else []
    d = next((m for m in attente if m['id'] == depense), None)
    pre = {'nom': d['libelle'], 'date': d['date'], 'valeur': d['montant'] - (d['tva'] or 0), 'tresorerie_id': d['id']} if d else {}
    return page(request, 'immobilisations.html', u, soc, biens=liste, attente=attente, pre=pre, ouvert=bool(d or nouveau), lieux=lieux,
                CATEGORIES=pilotage.CATEGORIES_IMMO, ETATS=pilotage.ETATS_IMMO)


def _bien(f):
    return {'nom': (f.get('nom') or '').strip()[:200], 'categorie': f.get('categorie') or '', 'date': _date(f.get('date')), 'valeur': entier(f.get('valeur')),
            'duree': entier(f.get('duree')), 'emplacement': (f.get('emplacement') or '').strip()[:120], 'responsable': (f.get('responsable') or '').strip()[:120],
            'serie': (f.get('serie') or '').strip()[:80]}


@routes.post('/immobilisations')
async def immobilisation_enreg(request: Request):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    iid, vals = entier(f.get('id')), _bien(f)
    if iid:
        vals['etat'] = 'panne' if f.get('etat') == 'panne' else 'service'
    return _agir(lambda cx: pilotage.enregistrer_immobilisation(cx, soc['id'], u['id'], vals, iid or None, entier(f.get('tresorerie_id'))),
                 f'/immobilisations/{iid}' if iid else '/immobilisations', f'{vals["nom"]} : enregistré au registre.')


@routes.get('/immobilisations/pdf')
def immobilisations_pdf(request: Request):
    u, soc = contexte(request, gerant=True)
    biens = lire(lambda cx: pilotage.liste_immobilisations(cx, soc['id']))
    if not biens:
        return aller('/immobilisations', erreur='Le registre est vide.')
    presents = [b for b in biens if b['etat'] != 'sorti']
    cols = [('N°', 44, 'g'), ('Bien', 180, 'g'), ('Emplacement et responsable', 130, 'g'), ('Mise en service', 66, 'g'), ('Durée', 44, 'g'), ('Valeur HT', 76, 'd'),
            ('Dotation de l’année', 74, 'd'), ('Cumul amorti', 76, 'd'), ('Valeur nette', 78, 'd')]
    lignes = [[b['numero'], b['nom'] + (f', n° {b["serie"]}' if b['serie'] else '') + (f' (sorti le {b["sortie_le"]:%d/%m/%Y} : {b["sortie_motif"]})' if b['etat'] == 'sorti' else ' (en panne)' if b['etat'] == 'panne' else ''),
               ', '.join(x for x in (b['emplacement'], b['responsable']) if x), f'{b["date"]:%d/%m/%Y}', f'{b["duree"]} ans' if b['duree'] else '', montant(b['valeur']),
               montant(b['dotation']), montant(b['cumul']), montant(b['nette'])] for b in biens]
    tot = [montant(sum(b[k] for b in presents)) for k in ('valeur', 'dotation', 'cumul', 'nette')]
    return _pdf(tableau_pdf(soc, 'Registre des immobilisations', f'{soc["raison_sociale"]} · situation au {date.today():%d/%m/%Y} · montants en {soc["devise_lib"]}', cols, lignes,
                            ['', 'Total des biens présents', '', '', ''] + tot, note='Amortissement linéaire au prorata du temps. Durées à confirmer par votre comptable.',
                            signatures=['Vérifié sur place par', 'Le gérant']), 'registre-immobilisations')


@routes.get('/immobilisations/{iid}', response_class=HTMLResponse)
def immobilisation(request: Request, iid: int):
    u, soc = contexte(request, gerant=True)
    b = next((b for b in lire(lambda cx: pilotage.liste_immobilisations(cx, soc['id'])) if b['id'] == iid), None)
    if not b:
        return aller('/immobilisations', erreur='Bien introuvable.')
    return page(request, 'immobilisation.html', u, soc, b=b, plan=pilotage.plan_amortissement(b), CATEGORIES=pilotage.CATEGORIES_IMMO, ETATS=pilotage.ETATS_IMMO)


@routes.post('/immobilisations/{iid}/sortir')
async def immobilisation_sortir(request: Request, iid: int):
    u, soc = contexte(request, gerant=True)
    f = await request.form()
    return _agir(lambda cx: pilotage.sortir_immobilisation(cx, soc['id'], u['id'], iid, f.get('motif'), _date(f.get('date'), date.today()), f.get('prix'), f.get('mode')),
                 f'/immobilisations/{iid}', 'Le bien est sorti du registre.')


# ------------------------------------------------------------------ organisation
@routes.get('/organisation', response_class=HTMLResponse)
def organisation(request: Request):
    u, soc = contexte(request, gerant=True)
    groupes = {}
    for code, (groupe, titre, aide, _) in modeles_docs.MODELES.items():
        groupes.setdefault(groupe, []).append({'code': code, 'titre': titre, 'aide': aide})
    return page(request, 'organisation.html', u, soc, p=lire(lambda cx: pilotage.bonnes_pratiques(cx, soc['id'], soc)), groupes=groupes)


@routes.post('/organisation/{code}')
async def organisation_cocher(request: Request, code: str):
    u, soc = contexte(request, gerant=True)
    fait = (await request.form()).get('fait') == '1'
    return _agir(lambda cx: pilotage.cocher_pratique(cx, soc['id'], u['id'], code, fait), '/organisation', 'C’est noté.')


@routes.get('/organisation/modeles/{fichier}')
def organisation_modele(request: Request, fichier: str):
    u, soc = contexte(request, gerant=True)
    code, _, ext = fichier.rpartition('.')
    if code not in modeles_docs.MODELES or ext not in ('docx', 'pdf'):
        return aller('/organisation', erreur='Document introuvable.')
    if ext == 'pdf':
        return _pdf(texte_pdf(soc, modeles_docs.MODELES[code][1], modeles_docs.blocs(code, soc)), code)
    return Response(modeles_docs.word(code, soc), media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={'Content-Disposition': f'attachment; filename="{code}.docx"'})
