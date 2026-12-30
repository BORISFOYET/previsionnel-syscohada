"""Pilotage : créances et relances, budget, paie simple, immobilisations, bonnes pratiques, marges par modèle et collection.

Mêmes règles que metier.py : chaque fonction reçoit une connexion déjà dans une transaction et filtre sur la société `sid`.
"""
import re
from datetime import date, timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import droits, metier
from .db import (achats, articles, avances, budgets, clients, clotures, documents, immobilisations, journal, paies, personnel,
                 pratiques, rapprochements, receptions, relances, tresorerie, utilisateurs)
from .metier import MOIS_FR, RESTE, ErreurMetier, arrondi, entier, mouvement, tracer


def _un(cx, table, sid, ident, message):
    r = cx.execute(select(table).where(table.c.id == ident, table.c.societe_id == sid)).mappings().first()
    if not r:
        raise ErreurMetier(message)
    return dict(r)


def nom_mois(mois):
    a, m = mois.split('-')
    return f'{MOIS_FR[int(m) - 1]} {a}'


# ---------------------------------------------------------------- créances
TRANCHES = ['Pas encore dû', '1 à 30 jours', '31 à 60 jours', '61 à 90 jours', 'Plus de 90 jours']
INDICATIFS = {'BJ': '229', 'BF': '226', 'CM': '237', 'CF': '236', 'KM': '269', 'CG': '242', 'CI': '225', 'CD': '243', 'GQ': '240',
              'GA': '241', 'GN': '224', 'GW': '245', 'ML': '223', 'NE': '227', 'SN': '221', 'TD': '235', 'TG': '228'}


def _tranche(retard):
    return 0 if retard <= 0 else min((retard - 1) // 30 + 1, 4)


def creances(cx, sid, jour=None):
    """Balance âgée : ce que chaque client doit, classé selon le retard. Sans échéance, le retard court depuis la facture."""
    jour = jour or date.today()
    par_client = {}
    for f in cx.execute(select(documents.c.id, documents.c.numero, documents.c.date, documents.c.echeance, documents.c.client_id,
                               documents.c.client_nom, documents.c.total_ttc, RESTE.label('reste'), clients.c.nom, clients.c.telephone)
                        .select_from(documents.outerjoin(clients, clients.c.id == documents.c.client_id))
                        .where(documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.statut == 'valide', RESTE > 0)
                        .order_by(func.coalesce(documents.c.echeance, documents.c.date), documents.c.id)).mappings():
        due = f['echeance'] or f['date']
        retard = (jour - due).days
        c = par_client.setdefault(f['client_id'] or 0, {
            'id': f['client_id'] or 0, 'nom': f['nom'] or f['client_nom'] or 'Sans client', 'telephone': f['telephone'] or '',
            'total': 0, 'echu': 0, 'retard': 0, 'tranches': [0] * 5, 'factures': [], 'relance': None, 'promesse': None})
        c['total'] += f['reste']
        c['tranches'][_tranche(retard)] += f['reste']
        c['echu'] += f['reste'] if retard > 0 else 0
        c['retard'] = max(c['retard'], retard)
        c['factures'].append({**f, 'due': due, 'retard': retard})
    for r in cx.execute(select(relances.c.client_id, relances.c.date, relances.c.promesse).where(relances.c.societe_id == sid)
                        .order_by(relances.c.id)):
        if r.client_id in par_client:
            par_client[r.client_id].update(relance=r.date, promesse=r.promesse)
    liste = sorted(par_client.values(), key=lambda c: (-c['echu'], -c['total']))
    tot = [sum(c['tranches'][i] for c in liste) for i in range(5)]
    return {'clients': liste, 'total': sum(tot), 'echu': sum(tot[1:]),
            'tranches': [{'nom': n, 'montant': t, 'part': t / sum(tot) if sum(tot) else 0} for n, t in zip(TRANCHES, tot)]}


def creance_client(cx, sid, cid):
    _un(cx, clients, sid, cid, 'Client introuvable.')
    return next((c for c in creances(cx, sid)['clients'] if c['id'] == cid), None)


def historique_relances(cx, sid, cid):
    return [dict(r) for r in cx.execute(
        select(relances, utilisateurs.c.nom.label('par')).select_from(relances.outerjoin(utilisateurs, utilisateurs.c.id == relances.c.utilisateur_id))
        .where(relances.c.societe_id == sid, relances.c.client_id == cid).order_by(relances.c.id.desc()).limit(30)).mappings()]


def message_relance(soc, c, deja):
    """Texte proposé, plus ferme quand le retard s'allonge ; le gérant peut le modifier avant l'envoi."""
    from .pdf import montant
    dev, echues = soc['devise_lib'], [f for f in c['factures'] if f['retard'] > 0]
    detail = '\n'.join(f'- {f["numero"]}, à régler pour le {f["due"]:%d/%m/%Y} : {montant(f["reste"], dev)}' for f in (echues or c['factures'])[:8])
    if not echues:
        return (f'Bonjour {c["nom"]}, petit rappel de {soc["raison_sociale"]} :\n{detail}\nMerci et à bientôt.')
    debut = f'Bonjour {c["nom"]}, sauf erreur de notre part, il vous reste {montant(c["echu"], dev)} à régler à {soc["raison_sociale"]} :\n{detail}\n'
    if c['retard'] > 60 or (c['retard'] > 30 and deja):
        return debut + ('Malgré notre précédent message, nous n’avons pas reçu votre paiement. ' if deja else '') + \
            'Merci de régler cette somme sous 8 jours, ou de nous proposer un échéancier dès aujourd’hui.'
    return debut + 'Pouvez-vous nous dire à quelle date vous pensez payer ? Si c’est déjà fait, merci de ne pas tenir compte de ce message.'


def numero_whatsapp(telephone, pays):
    """Numéro international attendu par wa.me. Sans indicatif, on ajoute celui du pays de la société."""
    t = (telephone or '').strip()
    international = t.startswith('+') or t.startswith('00')
    n = re.sub(r'\D', '', t)
    if t.startswith('00'):
        n = n[2:]
    if len(n) < 6:
        return ''
    ind = INDICATIFS.get(pays, '')
    if international or (n.startswith(ind) and len(n) >= len(ind) + 7):
        return n
    if pays in ('CD', 'GA') and n.startswith('0'):   # le 0 national y disparaît à l'international
        n = n[1:]
    return ind + n


def enregistrer_relance(cx, sid, uid, cid, message, promesse=None):
    c = creance_client(cx, sid, cid)
    if not c:
        raise ErreurMetier('Ce client ne doit plus rien.')
    cx.execute(insert(relances).values(societe_id=sid, client_id=cid, date=date.today(), montant=c['echu'] or c['total'],
                                       message=(message or '').strip()[:1000], promesse=promesse, utilisateur_id=uid))
    tracer(cx, sid, uid, 'promesse_paiement' if promesse else 'relance', f'{c["nom"]} {c["echu"] or c["total"]}')
    return c


# ---------------------------------------------------------------- budget
RUBRIQUES_BUDGET = {'ca': 'Ventes facturées (HT)',
                    **{k: v for k, v in metier.CATEGORIES_DEPENSES.items() if k not in metier.RUBRIQUES_INTERNES + ('remboursement_client',)}}


def _realise(cx, sid, debut, fin):
    r = {c: int(m or 0) for c, m in cx.execute(select(tresorerie.c.categorie, func.sum(tresorerie.c.montant)).where(
        tresorerie.c.societe_id == sid, tresorerie.c.sens == 'depense', tresorerie.c.annule.is_(False),
        tresorerie.c.date.between(debut, fin)).group_by(tresorerie.c.categorie)) if c in RUBRIQUES_BUDGET}
    r['ca'] = metier.tva_periode(cx, sid, debut, fin)['ca_ht']
    return r


def budget_annee(cx, sid, annee):
    """{rubrique: [12 montants]}"""
    out = {}
    for b in cx.execute(select(budgets).where(budgets.c.societe_id == sid, budgets.c.annee == annee)).mappings():
        out.setdefault(b['rubrique'], [0] * 12)[b['mois'] - 1] = b['montant']
    return out


def budget_mois(cx, sid, mois):
    """Prévu et réalisé du mois, puis du 1er janvier à la fin du mois."""
    a, m = (int(x) for x in mois.split('-'))
    debut, fin = metier.periode_mois(mois)
    prevu, rm, rc = budget_annee(cx, sid, a), _realise(cx, sid, debut, fin), _realise(cx, sid, date(a, 1, 1), fin)
    lignes = []
    for k, lib in RUBRIQUES_BUDGET.items():
        b = prevu.get(k, [0] * 12)
        l = {'code': k, 'nom': lib, 'prevu': b[m - 1], 'reel': rm.get(k, 0), 'prevu_c': sum(b[:m]), 'reel_c': rc.get(k, 0),
             'annee': sum(b), 'a_budget': k in prevu}
        for s in ('', '_c'):
            l['ecart' + s] = l['reel' + s] - l['prevu' + s]
            l['mauvais' + s] = l['ecart' + s] < 0 if k == 'ca' else l['ecart' + s] > 0
        if k == 'ca' or l['a_budget'] or l['reel_c']:
            lignes.append(l)
    dep = [l for l in lignes if l['code'] != 'ca']
    total = {k: sum(l[k] for l in dep) for k in ('prevu', 'reel', 'prevu_c', 'reel_c', 'annee', 'ecart', 'ecart_c')}
    return {'lignes': lignes, 'ca': lignes[0], 'depenses': dep, 'total': total, 'existe': bool(prevu), 'annee': a}


def enregistrer_budget(cx, sid, uid, annee, rubrique, montants):
    if rubrique not in RUBRIQUES_BUDGET:
        raise ErreurMetier('Rubrique inconnue.')
    if not 2000 <= annee <= 2100:
        raise ErreurMetier('Année invalide.')
    montants = [entier(v) for v in montants]
    if len(montants) != 12 or min(montants) < 0:
        raise ErreurMetier('Indiquez un montant positif pour chaque mois.')
    cx.execute(delete(budgets).where(budgets.c.societe_id == sid, budgets.c.annee == annee, budgets.c.rubrique == rubrique))
    if any(montants):
        cx.execute(insert(budgets), [dict(societe_id=sid, annee=annee, mois=i + 1, rubrique=rubrique, montant=v) for i, v in enumerate(montants)])
    tracer(cx, sid, uid, 'budget', f'{annee} {RUBRIQUES_BUDGET[rubrique]} {sum(montants)}')


def reprendre_budget(cx, sid, uid, annee, hausse=0.0):
    """Propose un budget à partir du réalisé de l'année précédente. Les rubriques déjà saisies ne changent pas."""
    if not -90 <= hausse <= 500:
        raise ErreurMetier('Variation à indiquer entre -90 % et 500 %.')
    deja, n = budget_annee(cx, sid, annee), 0
    reel = [_realise(cx, sid, *metier.periode_mois(f'{annee - 1}-{m:02d}')) for m in range(1, 13)]
    for k in RUBRIQUES_BUDGET:
        v = [max(arrondi(r.get(k, 0) * (1 + hausse / 100) / 100) * 100, 0) for r in reel]
        if k not in deja and any(v):
            enregistrer_budget(cx, sid, uid, annee, k, v)
            n += 1
    if not n:
        raise ErreurMetier(f'Rien à reprendre : aucune activité enregistrée en {annee - 1}, ou tout est déjà saisi.')
    return n


# ---------------------------------------------------------------- paie
def solde_avances(cx, sid):
    """{personnel_id: avances pas encore reprises sur un salaire}"""
    s = {p: int(m or 0) for p, m in cx.execute(select(avances.c.personnel_id, func.sum(avances.c.montant)).where(
        avances.c.societe_id == sid, avances.c.annulee.is_(False)).group_by(avances.c.personnel_id))}
    for p, m in cx.execute(select(paies.c.personnel_id, func.sum(paies.c.avances)).where(paies.c.societe_id == sid).group_by(paies.c.personnel_id)):
        s[p] = s.get(p, 0) - int(m or 0)
    return s


def liste_personnel(cx, sid):
    av = solde_avances(cx, sid)
    return [{**p, 'avance': av.get(p['id'], 0)} for p in cx.execute(
        select(personnel).where(personnel.c.societe_id == sid).order_by(personnel.c.actif.desc(), personnel.c.nom)).mappings()]


def enregistrer_personnel(cx, sid, uid, vals, pid=None):
    if not vals.get('nom'):
        raise ErreurMetier('Le nom est obligatoire.')
    if vals.get('salaire', 0) < 0 or vals.get('mode') not in metier.MODES:
        raise ErreurMetier('Vérifiez le salaire et le compte de paiement.')
    if pid:
        _un(cx, personnel, sid, pid, 'Personne introuvable.')
        cx.execute(update(personnel).where(personnel.c.id == pid).values(**vals))
    else:
        pid = cx.execute(insert(personnel).values(societe_id=sid, **vals)).inserted_primary_key[0]
    tracer(cx, sid, uid, 'personnel', vals['nom'])
    return pid


def quitter_personnel(cx, sid, uid, pid, revenir=False):
    p = _un(cx, personnel, sid, pid, 'Personne introuvable.')
    cx.execute(update(personnel).where(personnel.c.id == pid).values(actif=revenir, date_sortie=None if revenir else date.today()))
    tracer(cx, sid, uid, 'personnel_' + ('retour' if revenir else 'depart'), p['nom'])


def verser_avance(cx, sid, uid, pid, montant, mode, motif='', justificatif=None, d=None):
    p = _un(cx, personnel, sid, pid, 'Personne introuvable.')
    montant = entier(montant)
    if montant <= 0:
        raise ErreurMetier('Le montant doit être positif.')
    if mode not in metier.MODES_ENC:
        raise ErreurMetier('Choisissez le compte utilisé.')
    aid = cx.execute(insert(avances).values(societe_id=sid, personnel_id=pid, date=d or date.today(), montant=montant,
                                            motif=(motif or '')[:200])).inserted_primary_key[0]
    mouvement(cx, sid, uid, 'depense', mode, 'salaires', f'Avance sur salaire · {p["nom"]}', montant, d, tiers=p['nom'],
              justificatif=justificatif, avance_id=aid)
    return p


def annuler_avance(cx, sid, aid):
    a = _un(cx, avances, sid, aid, 'Avance introuvable.')
    if solde_avances(cx, sid).get(a['personnel_id'], 0) < a['montant']:
        raise ErreurMetier('Cette avance est déjà reprise sur un salaire : corrigez d’abord l’état de paie.')
    cx.execute(update(avances).where(avances.c.id == aid).values(annulee=True))


def etat_paie(cx, sid, mois):
    """Une ligne par personne présente dans le mois : ce qui est enregistré, sinon une proposition au salaire convenu."""
    debut, fin = metier.periode_mois(mois)
    faites = {p['personnel_id']: dict(p) for p in cx.execute(select(paies).where(paies.c.societe_id == sid, paies.c.mois == mois)).mappings()}
    out = []
    for p in liste_personnel(cx, sid):
        x = faites.get(p['id'])
        if not x:
            if (not p['actif'] and not (p['date_sortie'] and p['date_sortie'] >= debut)) or (p['date_entree'] and p['date_entree'] > fin):
                continue
            av = min(max(p['avance'], 0), p['salaire'])
            x = {'id': None, 'salaire': p['salaire'], 'primes': 0, 'retenues': 0, 'avances': av, 'net': p['salaire'] - av, 'paye': 0, 'note': ''}
        out.append({**x, 'personnel_id': p['id'], 'nom': p['nom'], 'poste': p['poste'], 'mode': p['mode'], 'telephone': p['telephone'],
                    'du_avance': p['avance'] + (x['avances'] if x['id'] else 0), 'reste': x['net'] - x['paye'] if x['id'] else 0})
    tot = {k: sum(l[k] for l in out) for k in ('salaire', 'primes', 'retenues', 'avances', 'net', 'paye', 'reste')}
    return {'lignes': out, 'total': tot, 'prets': sum(1 for l in out if l['id'])}


def preparer_paie(cx, sid, uid, mois, saisies):
    """saisies : {personnel_id: {salaire, primes, retenues, avances, note}}. Une paie déjà payée, même en partie, ne change plus."""
    if mois > date.today().strftime('%Y-%m'):
        raise ErreurMetier('Ce mois n’a pas encore commencé.')
    etat = {l['personnel_id']: l for l in etat_paie(cx, sid, mois)['lignes']}
    n = 0
    for pid, s in saisies.items():
        l = etat.get(pid)
        if not l:
            raise ErreurMetier('Personne introuvable pour ce mois.')
        if l['paye']:
            continue
        v = {k: entier(s.get(k)) for k in ('salaire', 'primes', 'retenues', 'avances')}
        if min(v.values()) < 0:
            raise ErreurMetier(f'{l["nom"]} : les montants ne peuvent pas être négatifs.')
        if v['avances'] > max(l['du_avance'], 0):
            raise ErreurMetier(f'{l["nom"]} : l’avance à reprendre dépasse ce qui reste dû ({max(l["du_avance"], 0)}).')
        net = v['salaire'] + v['primes'] - v['retenues'] - v['avances']
        if net < 0:
            raise ErreurMetier(f'{l["nom"]} : les retenues et l’avance dépassent le salaire.')
        v.update(net=net, note=(s.get('note') or '').strip()[:200])
        if not (v['salaire'] or v['primes']):    # rien à payer ce mois-ci
            if l['id']:
                cx.execute(delete(paies).where(paies.c.id == l['id'], paies.c.paye == 0))
            continue
        if l['id']:
            cx.execute(update(paies).where(paies.c.id == l['id'], paies.c.paye == 0).values(**v))
        else:
            try:
                with cx.begin_nested():
                    cx.execute(insert(paies).values(societe_id=sid, personnel_id=pid, mois=mois, **v))
            except IntegrityError:
                raise ErreurMetier('L’état de paie vient d’être enregistré par quelqu’un d’autre : rechargez la page.')
        n += 1
    tracer(cx, sid, uid, 'paie_preparee', f'{mois} : {n} personne(s)')
    return n


def paie(cx, sid, paie_id):
    x = _un(cx, paies, sid, paie_id, 'Paie introuvable.')
    p = _un(cx, personnel, sid, x['personnel_id'], 'Personne introuvable.')
    return {**x, 'nom': p['nom'], 'poste': p['poste'], 'telephone': p['telephone'], 'mode': p['mode'], 'reste': x['net'] - x['paye'],
            'avance_restante': solde_avances(cx, sid).get(p['id'], 0),
            'reglements': [dict(r) for r in cx.execute(select(*metier.COLS_TRESO).where(
                tresorerie.c.societe_id == sid, tresorerie.c.paie_id == paie_id).order_by(tresorerie.c.id)).mappings()]}


def payer_paie(cx, sid, uid, paie_id, montant, mode, reference='', justificatif=None, d=None):
    x = paie(cx, sid, paie_id)
    montant = entier(montant)
    # la condition sur le reste empêche deux paiements simultanés du même salaire
    if montant <= 0 or cx.execute(update(paies).where(paies.c.id == paie_id, paies.c.paye + montant <= paies.c.net)
                                  .values(paye=paies.c.paye + montant)).rowcount != 1:
        raise ErreurMetier(f'Montant à payer entre 1 et {x["reste"]}.' if x['reste'] else 'Ce salaire est déjà payé.')
    ref = (reference or '').strip()[:60]
    mouvement(cx, sid, uid, 'depense', mode, 'salaires', f'Salaire {nom_mois(x["mois"])} · {x["nom"]}' + (f' · réf. {ref}' if ref else ''),
              montant, d, tiers=x['nom'], justificatif=justificatif, paie_id=paie_id)
    return x


# ---------------------------------------------------------------- immobilisations
CATEGORIES_IMMO = {'machine': ('Machine et outillage', 5), 'energie': ('Groupe électrogène, solaire', 5), 'informatique': ('Informatique et téléphones', 3),
                   'mobilier': ('Mobilier et agencement', 10), 'vehicule': ('Véhicule', 4), 'batiment': ('Bâtiment', 20),
                   'terrain': ('Terrain (ne s’amortit pas)', 0), 'autre': ('Autre', 5)}
ETATS_IMMO = {'service': 'En service', 'panne': 'En panne', 'sorti': 'Sorti'}


def _jours360(debut, fin):
    """Jours entre deux dates incluses, en mois de 30 jours (usage comptable)."""
    return (fin.year - debut.year) * 360 + (fin.month - debut.month) * 30 + min(fin.day, 30) - min(debut.day, 30) + 1


def _fin_mois(d):
    return (d + timedelta(days=1)).month != d.month


def amorti(i, jour):
    """Amortissement cumulé, linéaire au prorata des jours, arrêté à la sortie du bien."""
    if i['sortie_le']:
        jour = min(jour, i['sortie_le'])
    if not i['duree'] or jour < i['date']:
        return 0
    jours = _jours360(i['date'], jour) + (max(30 - jour.day, 0) if _fin_mois(jour) else 0)   # février compte 30 jours
    return min(i['valeur'], arrondi(i['valeur'] * jours / (360 * i['duree'])))


def plan_amortissement(i):
    """Une ligne par exercice : dotation, cumul, valeur nette."""
    out, avant, a = [], 0, i['date'].year
    while i['duree'] and a <= i['date'].year + i['duree']:
        cumul = amorti(i, date(a, 12, 31))
        if cumul == avant and out:
            break
        out.append({'annee': a, 'dotation': cumul - avant, 'cumul': cumul, 'nette': i['valeur'] - cumul})
        avant, a = cumul, a + 1
    return out


def liste_immobilisations(cx, sid, jour=None):
    jour = jour or date.today()
    out = []
    for i in cx.execute(select(immobilisations).where(immobilisations.c.societe_id == sid).order_by(immobilisations.c.date, immobilisations.c.id)).mappings():
        cumul = amorti(i, jour)
        out.append({**i, 'cumul': cumul, 'nette': i['valeur'] - cumul, 'dotation': cumul - amorti(i, date(jour.year - 1, 12, 31)),
                    'fini': i['duree'] and cumul == i['valeur']})
    return out


def a_immobiliser(cx, sid):
    """Dépenses d'investissement payées dans la caisse mais absentes du registre."""
    liees = select(immobilisations.c.tresorerie_id).where(immobilisations.c.societe_id == sid, immobilisations.c.tresorerie_id.isnot(None))
    return [dict(m) for m in cx.execute(select(*metier.COLS_TRESO).where(
        tresorerie.c.societe_id == sid, tresorerie.c.categorie == 'investissement', tresorerie.c.annule.is_(False),
        tresorerie.c.id.notin_(liees)).order_by(tresorerie.c.date.desc()).limit(20)).mappings()]


def enregistrer_immobilisation(cx, sid, uid, vals, iid=None, tresorerie_id=None):
    if not vals.get('nom') or not vals.get('date'):
        raise ErreurMetier('Indiquez le nom du bien et sa date de mise en service.')
    if vals['date'] > date.today():
        raise ErreurMetier('La date ne peut pas être dans le futur.')
    if vals['categorie'] not in CATEGORIES_IMMO:
        raise ErreurMetier('Choisissez une catégorie.')
    if vals['valeur'] <= 0:
        raise ErreurMetier('Indiquez la valeur d’achat.')
    if vals['categorie'] == 'terrain':
        vals['duree'] = 0
    elif not 1 <= vals['duree'] <= 50:
        raise ErreurMetier('Durée d’utilisation : entre 1 et 50 ans.')
    if iid:
        i = _un(cx, immobilisations, sid, iid, 'Bien introuvable.')
        if i['etat'] == 'sorti':
            raise ErreurMetier('Ce bien est sorti du registre.')
        cx.execute(update(immobilisations).where(immobilisations.c.id == iid).values(**vals))
        tracer(cx, sid, uid, 'immobilisation_modifiee', f'{i["numero"]} {vals["nom"]}')
        return iid
    if tresorerie_id and tresorerie_id not in [m['id'] for m in a_immobiliser(cx, sid)]:
        raise ErreurMetier('Cette dépense est déjà dans le registre.')
    for _ in range(5):
        n = max([int(x[3:]) for x, in cx.execute(select(immobilisations.c.numero).where(immobilisations.c.societe_id == sid))] or [0]) + 1
        try:
            with cx.begin_nested():
                iid = cx.execute(insert(immobilisations).values(societe_id=sid, numero=f'IM-{n:03d}', tresorerie_id=tresorerie_id or None,
                                                                **vals)).inserted_primary_key[0]
            break
        except IntegrityError:
            continue
    else:
        raise ErreurMetier('Enregistrement impossible, réessayez.')
    tracer(cx, sid, uid, 'immobilisation', f'IM-{n:03d} {vals["nom"]} {vals["valeur"]}')
    return iid


def sortir_immobilisation(cx, sid, uid, iid, motif, d=None, prix=0, mode=''):
    i = _un(cx, immobilisations, sid, iid, 'Bien introuvable.')
    d, prix = d or date.today(), entier(prix)
    if i['etat'] == 'sorti':
        raise ErreurMetier('Ce bien est déjà sorti.')
    if not (motif or '').strip():
        raise ErreurMetier('Indiquez pourquoi le bien sort : vendu, volé, hors d’usage…')
    if d > date.today() or d < i['date']:
        raise ErreurMetier('Date de sortie incorrecte.')
    cx.execute(update(immobilisations).where(immobilisations.c.id == iid).values(etat='sorti', sortie_le=d, sortie_motif=motif.strip()[:200]))
    if prix > 0:
        mouvement(cx, sid, uid, 'recette', mode, 'autres_recettes', f'Vente du matériel {i["numero"]} · {i["nom"]}', prix, d)
    tracer(cx, sid, uid, 'immobilisation_sortie', f'{i["numero"]} {i["nom"]} : {motif}')
    return i


# ---------------------------------------------------------------- bonnes pratiques
PRATIQUES = [   # cochées par le gérant : le kit ne peut pas les vérifier
    ('comptes_marchands', 'Les comptes Orange Money et MoMo sont au nom de l’entreprise', 'Un numéro personnel mélange votre argent et celui de l’entreprise.'),
    ('stock_ferme', 'Le stock et les matières sont dans un local fermé à clé', 'Une seule personne garde la clé et en répond.'),
    ('contrats', 'Chaque employé a un contrat écrit et une fiche de poste signée', 'Des modèles de fiches de poste sont disponibles plus bas.'),
    ('reglement', 'Le règlement intérieur est remis et affiché', 'Un modèle à adapter est disponible plus bas.'),
    ('conventions', 'Chaque partenaire de dépôt-vente a signé une convention', 'Sans écrit, vous ne pourrez pas réclamer un article perdu.'),
    ('sauvegarde', 'Vous téléchargez l’export complet chaque trimestre', 'Page Ma société, bouton « Télécharger toutes mes données ».'),
]


def bonnes_pratiques(cx, sid, soc):
    """Points vérifiés par le kit, puis points cochés à la main. Chacun : (titre, explication, fait, lien)."""
    auj = date.today()
    recent = lambda t, jours: (cx.execute(select(func.max(t.c.date)).where(t.c.societe_id == sid)).scalar() or date.min) >= auj - timedelta(days=jours)
    inventaire = cx.execute(select(func.max(journal.c.quand)).where(journal.c.societe_id == sid, journal.c.action == 'inventaire')).scalar()
    emp = cx.execute(select(utilisateurs.c.fonction).where(utilisateurs.c.societe_id == sid, utilisateurs.c.role == 'employe',
                                                           utilisateurs.c.actif.is_(True))).scalars().all()
    budget = cx.execute(select(func.count()).where(budgets.c.societe_id == sid, budgets.c.annee == auj.year)).scalar()
    auto = [
        ('Photo du reçu exigée à partir d’un montant', 'Chaque sortie d’argent importante garde sa preuve.', bool(soc['seuil_justificatif']), '/societe#regles'),
        ('Accord du gérant exigé pour les grosses dépenses', 'Un employé ne sort pas une somme importante sans vous.', bool(soc['seuil_validation']), '/societe#regles'),
        ('Caisse clôturée cette semaine', 'Comptez les espèces chaque soir : l’écart se retrouve le jour même, pas un mois après.', recent(clotures, 7), '/caisse#cloture'),
        ('Comptes vérifiés ce mois-ci', 'Comparez Orange Money, MoMo et banque à leur relevé.', recent(rapprochements, 31), '/comptes'),
        ('Inventaire fait dans les 3 derniers mois', 'Compter le stock est le seul moyen de voir une perte.', bool(inventaire and inventaire.date() >= auj - timedelta(days=92)), '/stocks/inventaire'),
        ('Budget de l’année saisi', 'Vous voyez les dépassements avant la fin du mois.', bool(budget), '/budget'),
    ]
    if emp:
        auto.append(('Chaque employé a une fonction précise', 'Caissier, vendeur, magasinier : chacun ne voit que son travail.', all(emp), '/equipe'))
    if soc['atelier']:
        auto.append(('La personne qui commande ne contrôle pas la livraison', 'Deux regards sur chaque achat.', bool(soc['reception_separee']), '/societe#atelier'))
        auto.append(('Un employé peut contrôler les livraisons', 'Quand vous commandez, un magasinier ou un polyvalent doit compter ce qui arrive.',
                     any('recevoir' in droits.de({'role': 'employe', 'fonction': f}) for f in emp), '/equipe'))
    faits = dict(cx.execute(select(pratiques.c.code, pratiques.c.fait_le).where(pratiques.c.societe_id == sid)).all())
    main = [{'code': c, 'titre': t, 'aide': a, 'fait': faits.get(c)} for c, t, a in PRATIQUES if c != 'conventions' or soc['atelier']]
    auto = [{'titre': t, 'aide': a, 'fait': f, 'lien': l} for t, a, f, l in auto]
    return {'auto': auto, 'main': main, 'faits': sum(bool(x['fait']) for x in auto + main), 'total': len(auto) + len(main)}


def cocher_pratique(cx, sid, uid, code, fait):
    if code not in [p[0] for p in PRATIQUES]:
        raise ErreurMetier('Point inconnu.')
    cx.execute(delete(pratiques).where(pratiques.c.societe_id == sid, pratiques.c.code == code))
    if fait:
        cx.execute(insert(pratiques).values(societe_id=sid, code=code, fait_le=date.today()))
    tracer(cx, sid, uid, 'pratique', f'{code} : {"fait" if fait else "à faire"}')


# ---------------------------------------------------------------- contrôle : une même personne fait tout
def cumul_achats(cx, sid, debut, fin):
    """Achats réglés dans la période où la même personne a commandé, réceptionné et payé."""
    payeurs = {}
    for a, u in cx.execute(select(tresorerie.c.achat_id, tresorerie.c.utilisateur_id).where(
            tresorerie.c.societe_id == sid, tresorerie.c.achat_id.isnot(None), tresorerie.c.annule.is_(False),
            tresorerie.c.date.between(debut, fin)).distinct()):
        payeurs.setdefault(a, set()).add(u)
    if not payeurs:
        return []
    out = {}
    for r in cx.execute(select(achats.c.id, achats.c.numero, achats.c.date, achats.c.paye, achats.c.cree_par, utilisateurs.c.nom.label('par'))
                        .select_from(achats.join(receptions, receptions.c.achat_id == achats.c.id)
                                     .outerjoin(utilisateurs, utilisateurs.c.id == achats.c.cree_par))
                        .where(achats.c.societe_id == sid, achats.c.id.in_(list(payeurs)), receptions.c.utilisateur_id == achats.c.cree_par)
                        .order_by(achats.c.id.desc())).mappings():
        if r['cree_par'] in payeurs[r['id']]:
            out[r['id']] = dict(r)
    return list(out.values())


# ---------------------------------------------------------------- tableau de bord
def marges_groupees(cx, sid, marges):
    """Regroupe les marges par modèle (toutes tailles et couleurs ensemble) et par collection."""
    arts = {a['id']: a for a in cx.execute(select(articles.c.id, articles.c.nom, articles.c.modele_id, articles.c.collection)
                                           .where(articles.c.societe_id == sid)).mappings()}
    modeles, collections, couts = {}, {}, set()
    for m in marges:
        a = arts.get(m['article_id'])
        tete = arts.get(a['modele_id']) or a if a else None
        cout = m['cout'] if m['article_id'] not in couts else 0    # le coût est celui de l'article, même vendu sous deux libellés
        couts.add(m['article_id'])
        cibles = [(modeles, tete['id'] if tete else m['designation'], tete['nom'] if tete else m['designation'])]
        coll = ((a['collection'] or (tete['collection'] if tete else '')) or '').strip() if a else ''
        if coll:
            cibles.append((collections, coll.lower(), coll))
        for groupe, cle, nom in cibles:
            g = groupe.setdefault(cle, {'nom': nom, 'quantite': 0, 'ca': 0, 'cout': 0})
            g['quantite'] += m['quantite']; g['ca'] += m['ca']; g['cout'] += cout
    def fin(g):
        for x in g.values():
            x['marge'] = x['ca'] - x['cout']
            x['taux'] = x['marge'] / x['ca'] if x['ca'] else 0
        return sorted(g.values(), key=lambda x: -x['marge'])
    return fin(modeles), fin(collections)


def complements(cx, sid, tb):
    """Blocs ajoutés au tableau de bord du gérant."""
    debut, fin = tb['debut'], tb['fin']
    remises = metier.remises_accordees(cx, sid, debut, fin)
    vendeurs = {}
    for r in remises:
        v = vendeurs.setdefault(r['par'] or 'Inconnu', {'nom': r['par'] or 'Inconnu', 'nb': 0, 'montant': 0})
        v['nb'] += 1
        v['montant'] += r['manque']
    modeles, collections = marges_groupees(cx, sid, metier.marges_articles(cx, sid, debut, fin))
    b = budget_mois(cx, sid, tb['mois'])
    paie_due = int(cx.execute(select(func.coalesce(func.sum(paies.c.net - paies.c.paye), 0)).where(paies.c.societe_id == sid)).scalar())
    total_remises = sum(r['manque'] for r in remises)
    return {'canaux': metier.ca_par_canal(cx, sid, debut, fin), 'creances': creances(cx, sid),
            'remises': sorted(vendeurs.values(), key=lambda v: -v['montant']), 'total_remises': total_remises,
            'part_remises': total_remises / (tb['ca_ht'] + total_remises) if tb['ca_ht'] + total_remises > 0 else 0,
            'modeles': modeles, 'collections': collections, 'budget': b if b['existe'] else None, 'paie_due': paie_due,
            'cumuls': cumul_achats(cx, sid, debut, fin)}
