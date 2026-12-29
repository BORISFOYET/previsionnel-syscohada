"""Règles de gestion : documents, numérotation, encaissements, caisse, stocks, livres, TVA, tableau de bord.

Chaque fonction reçoit une connexion `cx` (déjà dans une transaction) et l'identifiant de la société `sid` :
aucune donnée n'est lue ou écrite sans ce filtre.
"""
import base64
import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from .db import (achats, articles, clients, clotures, demandes, documents, journal, lieux, lignes, paies, rapprochements,
                 stock_lieux, stock_mvts, tresorerie, utilisateurs)

PAYS = json.loads((Path(__file__).resolve().parent / 'data' / 'pays.json').read_text(encoding='utf-8'))['pays']

# comptes de l'entreprise ; « mobile_money » reste pour les autres opérateurs (Wave, Moov, Airtel…)
MODES = {'especes': 'Espèces', 'orange_money': 'Orange Money', 'mtn_momo': 'MTN MoMo',
         'mobile_money': 'Autre Mobile Money', 'banque': 'Banque'}
# argent de l'entreprise reçu (ou avancé) sur le compte personnel du gérant : suivi à part, jamais compté dans les comptes
PERSO = 'compte_perso'
MODES_ENC = {**MODES, PERSO: 'Compte personnel du gérant'}
CANAUX = {'boutique': 'Boutique', 'whatsapp': 'WhatsApp', 'en_ligne': 'Site ou réseaux sociaux', 'etranger': 'Étranger',
          'evenement': 'Événement', 'partenaire': 'Partenaire ou revendeur'}
STATUTS_COMMANDE = {'recue': 'Reçue', 'en_cours': 'En cours', 'prete': 'Prête', 'livree': 'Livrée', 'annulee': 'Annulée'}
COMMANDE_OUVERTE = ('recue', 'en_cours', 'prete')
CHAMPS_LIGNE = ('article_id', 'designation', 'quantite', 'prix', 'remise', 'tva', 'ordre', 'nature')

# Rubriques du livre de recettes et de dépenses (système minimal de trésorerie, SYSCOHADA révisé)
CATEGORIES_RECETTES = {
    'ventes': 'Ventes et prestations encaissées',
    'acompte': 'Acomptes reçus sur commandes',
    'apport': "Apport de l'exploitant",
    'emprunt': 'Emprunt reçu',
    'autres_recettes': 'Autres recettes',
    'ecart_caisse': 'Écart de caisse (excédent)',
    'virement_interne': 'Virement entre comptes',
}
CATEGORIES_DEPENSES = {
    'achats_marchandises': 'Achats de marchandises',
    'achats_matieres': 'Achats de matières et fournitures',
    'transport': 'Transport',
    'livraison': 'Livraisons aux clients (livreurs)',
    'loyer': 'Loyer',
    'eau_electricite': 'Eau et électricité',
    'telecom': 'Téléphone et internet',
    'salaires': 'Salaires et charges sociales',
    'impots_taxes': 'Impôts et taxes',
    'tva_reversee': "TVA reversée à l'État",
    'entretien': 'Entretien et réparations',
    'frais_bancaires': 'Frais bancaires et Mobile Money',
    'remboursement_emprunt': "Remboursement d'emprunt",
    'investissement': 'Achat de matériel (investissement)',
    'prelevement': "Prélèvement de l'exploitant",
    'remboursement_client': 'Remboursement client',
    'autres_depenses': 'Autres dépenses',
    'ecart_caisse': 'Écart de caisse (manquant)',
    'virement_interne': 'Virement entre comptes',
}
RUBRIQUES_INTERNES = ('ecart_caisse', 'virement_interne', 'acompte')   # posées par le kit, jamais saisies à la main
HORS_ACTIVITE = ('ecart_caisse', 'virement_interne')                  # exclues des totaux de recettes et de dépenses
SANS_JUSTIFICATIF = ('prelevement', 'remboursement_client', 'virement_interne', 'ecart_caisse')
# nature des articles suivis en stock ; seuls NATURES_VENTE apparaissent à la vente
NATURES = {'marchandise': 'Marchandise (revente)', 'fini': 'Produit fini (fabriqué)', 'matiere': 'Matière ou fourniture',
           'emballage': 'Emballage'}
NATURES_VENTE = ('marchandise', 'fini')
TYPES_MVT = {'entree': 'Entrée', 'sortie': 'Vente', 'inventaire': 'Inventaire', 'retour': 'Retour client', 'offert': 'Offert',
             'transfert': 'Transfert', 'production': 'Utilisé en fabrication', 'fabrication': 'Fabriqué', 'perte': 'Perte'}
PREFIXES = {'devis': 'D', 'commande': 'BC', 'facture': 'F', 'avoir': 'AV'}
# tout sauf la photo du justificatif, trop lourde pour les listes
COLS_TRESO = [c for c in tresorerie.c if c.name != 'justificatif'] + [
    (func.coalesce(func.length(tresorerie.c.justificatif), 0) > 0).label('a_justificatif')]


def reste_du(d):
    return d['total_ttc'] - (d['avoir_ttc'] or 0) - d['paye']


# un article « modèle » n'a pas de stock à lui : ce sont ses variantes qui alertent
EN_ALERTE = and_(articles.c.actif.is_(True), articles.c.type == 'produit', articles.c.est_modele.is_not(True),
                 articles.c.stock <= articles.c.seuil_alerte)
RESTE = documents.c.total_ttc - func.coalesce(documents.c.avoir_ttc, 0) - documents.c.paye


class ErreurMetier(Exception):
    pass


def tracer(cx, sid, uid, action, detail=''):
    cx.execute(insert(journal).values(societe_id=sid, utilisateur_id=uid, action=action, detail=str(detail)[:500]))


# ---------------------------------------------------------------- calculs
def arrondi(x):
    """Arrondi commercial (0,5 vers le haut), identique à celui de l'écran."""
    return int(math.floor(float(x) + 0.5 + 1e-9))


def calcul_ligne(q, prix, remise, tva):
    ht = arrondi(float(q) * int(prix) * (1 - float(remise or 0) / 100))
    return ht, arrondi(ht * float(tva))


def totaux(lgs):
    ht = tv = 0
    par_taux = {}
    for l in lgs:
        h, t = calcul_ligne(l['quantite'], l['prix'], l.get('remise', 0), l['tva'])
        ht += h
        tv += t
        p = par_taux.setdefault(round(float(l['tva']), 4), [0, 0])
        p[0] += h
        p[1] += t
    return {'ht': ht, 'tva': tv, 'ttc': ht + tv, 'par_taux': sorted(par_taux.items())}


def _nombre(v, defaut=0.0):
    try:
        return float(str(v).replace(' ', '').replace(' ', '').replace(',', '.'))
    except (TypeError, ValueError):
        return defaut


def entier(v, defaut=0):
    return int(round(_nombre(v, defaut)))


# ---------------------------------------------------------------- numérotation
def _prochain_numero(cx, sid, type_, annee):
    prefixe = f'{PREFIXES[type_]}-{annee}-'
    rows = cx.execute(select(documents.c.numero).where(documents.c.societe_id == sid, documents.c.type == type_,
                                                       documents.c.numero.like(prefixe + '%'))).scalars().all()
    n = max((int(r.rsplit('-', 1)[1]) for r in rows if r), default=0) + 1
    return f'{prefixe}{n:04d}'


def _attribuer_numero(cx, sid, doc_id, type_, d):
    for _ in range(5):
        num = _prochain_numero(cx, sid, type_, d.year)
        try:
            with cx.begin_nested():
                cx.execute(update(documents).where(documents.c.id == doc_id).values(numero=num))
            return num
        except IntegrityError:
            continue
    raise ErreurMetier('Numérotation impossible, réessayez.')


def _attribuer_recu(cx, sid, mid, d):
    """Reçu de paiement client : numérotation continue, distincte de celle des factures."""
    prefixe = f'R-{d.year}-'
    for _ in range(5):
        nums = cx.execute(select(tresorerie.c.recu).where(tresorerie.c.societe_id == sid,
                                                          tresorerie.c.recu.like(prefixe + '%'))).scalars().all()
        num = f'{prefixe}{max((int(r.rsplit("-", 1)[1]) for r in nums), default=0) + 1:04d}'
        try:
            with cx.begin_nested():
                cx.execute(update(tresorerie).where(tresorerie.c.id == mid).values(recu=num))
            return num
        except IntegrityError:
            continue
    raise ErreurMetier('Numérotation du reçu impossible, réessayez.')


def _prochaine_piece(cx, sid):
    return (cx.execute(select(func.max(tresorerie.c.numero)).where(tresorerie.c.societe_id == sid)).scalar() or 0) + 1


# ---------------------------------------------------------------- lectures
def document(cx, sid, doc_id):
    d = cx.execute(select(documents).where(documents.c.id == doc_id, documents.c.societe_id == sid)).mappings().first()
    if not d:
        raise ErreurMetier('Document introuvable.')
    lgs = cx.execute(select(lignes).where(lignes.c.document_id == doc_id).order_by(lignes.c.ordre)).mappings().all()
    return dict(d), [dict(l) for l in lgs]


def article(cx, sid, art_id):
    a = cx.execute(select(articles).where(articles.c.id == art_id, articles.c.societe_id == sid)).mappings().first()
    if not a:
        raise ErreurMetier('Article introuvable.')
    return dict(a)


def prix_courant(a):
    """Prix de vente HT du jour : le prix soldé tant que la solde décidée par le gérant court."""
    if a.get('prix_solde') and (not a.get('solde_fin') or a['solde_fin'] >= date.today()):
        return a['prix_solde']
    return a['prix_vente']


def _client_nom(cx, sid, client_id):
    if not client_id:
        return None, ''
    c = cx.execute(select(clients.c.id, clients.c.nom).where(clients.c.id == client_id,
                                                             clients.c.societe_id == sid)).first()
    if not c:
        raise ErreurMetier('Client introuvable.')
    return c.id, c.nom


# ---------------------------------------------------------------- lignes saisies
def ligne_livraison(montant_ttc, tva, ordre=99):
    """Frais de livraison facturés au client, sur une ligne à part (saisis TTC)."""
    ttc = entier(montant_ttc)
    if ttc < 0:
        raise ErreurMetier('Les frais de livraison ne peuvent pas être négatifs.')
    if not ttc:
        return []
    return [{'article_id': None, 'designation': 'Frais de livraison', 'quantite': 1, 'prix': arrondi(ttc / (1 + float(tva))),
             'remise': 0, 'tva': tva, 'ordre': ordre, 'nature': 'livraison'}]


def remise_maximale(lgs):
    return max((float(l.get('remise') or 0) for l in lgs), default=0)


def preparer_lignes(cx, sid, brutes, prix_libre=True, remise_max=0):
    """brutes : liste de dict {article_id, designation, quantite, prix, remise, tva}.
    prix_libre=False (employé) : prix et TVA imposés par le catalogue, remise limitée à remise_max (%)."""
    out = []
    for i, b in enumerate(brutes):
        q = _nombre(b.get('quantite'))
        if q <= 0:
            continue
        art = None
        if b.get('article_id'):
            art = article(cx, sid, int(b['article_id']))
        des = (b.get('designation') or (art['nom'] if art else '')).strip()
        if not des:
            raise ErreurMetier(f'Ligne {i + 1} : indiquez une désignation.')
        if prix_libre or not art:
            if not prix_libre and not art:
                raise ErreurMetier('Choisissez les articles dans le catalogue.')
            prix = entier(b.get('prix'), prix_courant(art) if art else 0)
            remise = min(max(_nombre(b.get('remise')), 0), 100)
            tva = _nombre(b.get('tva'), art['tva'] if art else 0)
        else:
            prix, tva, des = prix_courant(art), art['tva'], art['nom']
            remise = min(max(_nombre(b.get('remise')), 0), 100)
            if remise > (remise_max or 0) + 1e-9:
                raise ErreurMetier(f'Remise de {remise:g} % au-dessus de votre plafond ({remise_max or 0:g} %) : '
                                   'demandez au gérant.')
        if prix < 0:
            raise ErreurMetier(f'Ligne {i + 1} : le prix ne peut pas être négatif.')
        out.append({'article_id': art['id'] if art else None, 'designation': des[:300], 'quantite': q,
                    'prix': prix, 'remise': remise, 'tva': tva, 'ordre': i, 'nature': ''})
    if not out:
        raise ErreurMetier('Ajoutez au moins une ligne avec une quantité.')
    return out


def _ecrire_lignes(cx, doc_id, lgs):
    cx.execute(lignes.delete().where(lignes.c.document_id == doc_id))
    cx.execute(insert(lignes), [{**l, 'document_id': doc_id} for l in lgs])


# ---------------------------------------------------------------- devis et factures
def enregistrer_document(cx, sid, uid, type_, client_id, d, lgs, note='', echeance=None, doc_id=None, canal='boutique',
                         livreur='', lieu_id=None):
    """Crée ou modifie un devis ou une commande (numérotés dès leur création), ou une facture brouillon (numérotée à la
    validation)."""
    if type_ not in ('devis', 'commande', 'facture'):
        raise ErreurMetier('Type de document inconnu.')
    cid, cnom = _client_nom(cx, sid, client_id)
    if type_ == 'facture' and not cid:
        raise ErreurMetier('Choisissez un client (ou utilisez la vente au comptoir).')
    if type_ == 'commande' and not cid:
        raise ErreurMetier('Choisissez le client qui passe la commande.')
    t = totaux(lgs)
    vals = dict(client_id=cid, client_nom=cnom, date=d, echeance=echeance, note=note or '',
                total_ht=t['ht'], total_tva=t['tva'], total_ttc=t['ttc'],
                canal=canal if canal in CANAUX else 'boutique', livreur=(livreur or '').strip()[:120],
                lieu_id=lieu_secondaire(cx, sid, lieu_id))
    initial = 'recue' if type_ == 'commande' else 'brouillon'
    if doc_id:
        doc, _ = document(cx, sid, doc_id)
        if doc['type'] != type_ or doc['statut'] != initial:
            raise ErreurMetier('Cette commande est déjà en cours : elle ne peut plus être modifiée.' if type_ == 'commande'
                               else 'Ce document est validé : il ne peut plus être modifié.')
        if t['ttc'] < doc['paye']:
            raise ErreurMetier(f'Le total ne peut pas être inférieur à l’acompte déjà reçu ({doc["paye"]}).')
        cx.execute(update(documents).where(documents.c.id == doc_id).values(**vals))
    else:
        doc_id = cx.execute(insert(documents).values(societe_id=sid, type=type_, statut=initial, cree_par=uid,
                                                     **vals)).inserted_primary_key[0]
        if type_ in ('devis', 'commande'):
            _attribuer_numero(cx, sid, doc_id, type_, d)
    _ecrire_lignes(cx, doc_id, lgs)
    tracer(cx, sid, uid, f'{type_}_enregistre', f'#{doc_id} {t["ttc"]}')
    return doc_id


def statut_devis(cx, sid, uid, doc_id, statut):
    doc, _ = document(cx, sid, doc_id)
    if doc['type'] != 'devis' or doc['statut'] == 'converti' or statut not in ('brouillon', 'accepte', 'refuse'):
        raise ErreurMetier('Changement impossible.')
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut=statut))
    tracer(cx, sid, uid, 'devis_statut', f'{doc["numero"]} {statut}')


def convertir_devis(cx, sid, uid, doc_id, vers='facture'):
    """Devis accepté -> facture en brouillon, ou commande (pour encaisser un acompte et livrer plus tard)."""
    doc, lgs = document(cx, sid, doc_id)
    if doc['type'] != 'devis' or doc['statut'] in ('converti', 'refuse'):
        raise ErreurMetier('Ce devis ne peut plus être transformé.')
    if not doc['client_id']:
        raise ErreurMetier('Ajoutez un client au devis avant de le transformer.')
    lgs = [{k: l[k] for k in CHAMPS_LIGNE} for l in lgs]
    fid = enregistrer_document(cx, sid, uid, vers, doc['client_id'], date.today(), lgs, canal=doc['canal'],
                               livreur=doc['livreur'], lieu_id=doc['lieu_id'], note=f'Selon devis {doc["numero"]}')
    cx.execute(update(documents).where(documents.c.id == fid).values(origine_id=doc_id))
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut='converti'))
    tracer(cx, sid, uid, 'devis_converti', f'{doc["numero"]} -> {vers} #{fid}')
    return fid


# ---------------------------------------------------------------- stock par lieu
def lieu_secondaire(cx, sid, lieu_id):
    """Identifiant à enregistrer pour un lieu : None pour le lieu principal, dont le stock est « le total moins les autres »."""
    if not lieu_id:
        return None
    l = cx.execute(select(lieux.c.id, lieux.c.principal).where(lieux.c.id == int(lieu_id), lieux.c.societe_id == sid)).first()
    if not l:
        raise ErreurMetier('Lieu introuvable.')
    return None if l.principal else l.id


def quantite_lieu(cx, a, lieu_id=None):
    """Stock de l'article dans un lieu (None = principal)."""
    q = select(func.coalesce(func.sum(stock_lieux.c.quantite), 0)).where(stock_lieux.c.article_id == a['id'])
    if lieu_id:
        return float(cx.execute(q.where(stock_lieux.c.lieu_id == lieu_id)).scalar())
    return round(a['stock'] - float(cx.execute(q).scalar()), 6)


def _bouger_lieu(cx, sid, art_id, lieu_id, q):
    if not lieu_id:
        return
    ou = (stock_lieux.c.article_id == art_id) & (stock_lieux.c.lieu_id == lieu_id)
    if not cx.execute(update(stock_lieux).where(ou).values(quantite=stock_lieux.c.quantite + q)).rowcount:
        cx.execute(insert(stock_lieux).values(societe_id=sid, article_id=art_id, lieu_id=lieu_id, quantite=q))


def bouger(cx, sid, uid, a, q, type_, libelle, d=None, lieu_id=None, cout=None, document_id=None):
    """Mouvement de stock signé, dans un lieu. Refuse de sortir plus que ce que le lieu contient."""
    if q < 0:
        dispo = quantite_lieu(cx, a, lieu_id)
        if dispo + q < -1e-6:
            ou = ''
            if lieu_id or abs(dispo - a['stock']) > 1e-6:
                nom = cx.execute(select(lieux.c.nom).where(
                    lieux.c.id == lieu_id if lieu_id else (lieux.c.societe_id == sid) & lieux.c.principal.is_(True))).scalar()
                ou = f' à « {nom} »'
            raise ErreurMetier(f'Stock insuffisant pour « {a["nom"]} » : il en reste {max(dispo, 0):g}{ou}. '
                               'Enregistrez d’abord l’entrée en stock.')
    cx.execute(insert(stock_mvts).values(societe_id=sid, article_id=a['id'], date=d or date.today(), type=type_, quantite=q,
                                         cout_unitaire=a['cump'] if cout is None else cout, libelle=libelle[:300],
                                         document_id=document_id, lieu_id=lieu_id, utilisateur_id=uid))
    cx.execute(update(articles).where(articles.c.id == a['id']).values(stock=articles.c.stock + q))
    _bouger_lieu(cx, sid, a['id'], lieu_id, q)


def _sortie_stock(cx, sid, uid, lgs, d, doc_id, libelle, signe=-1, type_='sortie', lieu_id=None):
    """Mouvements de stock des lignes d'articles suivis en stock. Retourne le coût total (CUMP)."""
    cout = 0.0
    for l in lgs:
        if not l.get('article_id'):
            continue
        a = article(cx, sid, l['article_id'])
        if a['type'] != 'produit':
            continue
        q = signe * float(l['quantite'])
        bouger(cx, sid, uid, a, q, type_, libelle, d, lieu_id, document_id=doc_id)
        cout += abs(q) * a['cump']
    return round(cout)


def valider_facture(cx, sid, uid, doc_id):
    doc, lgs = document(cx, sid, doc_id)
    if doc['type'] != 'facture' or doc['statut'] != 'brouillon':
        raise ErreurMetier('Seule une facture en brouillon peut être validée.')
    num = _attribuer_numero(cx, sid, doc_id, 'facture', doc['date'])
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut='valide'))
    _sortie_stock(cx, sid, uid, lgs, doc['date'], doc_id, f'Facture {num}', lieu_id=doc['lieu_id'])
    tracer(cx, sid, uid, 'facture_validee', f'{num} {doc["total_ttc"]}')
    return num


def supprimer_brouillon(cx, sid, uid, doc_id):
    doc, _ = document(cx, sid, doc_id)
    if doc['statut'] != 'brouillon' or doc['type'] != 'facture':
        raise ErreurMetier('Seule une facture en brouillon peut être supprimée.')
    cx.execute(documents.delete().where(documents.c.id == doc_id))
    tracer(cx, sid, uid, 'brouillon_supprime', f'#{doc_id}')


def annuler_par_avoir(cx, sid, uid, doc_id, motif=''):
    """Avoir total : la facture validée n'est jamais modifiée ; un avoir numéroté l'annule et remet le stock."""
    doc, lgs = document(cx, sid, doc_id)
    if doc['type'] != 'facture' or doc['statut'] != 'valide':
        raise ErreurMetier('Seule une facture validée peut être annulée par un avoir.')
    if doc['avoir_ttc']:
        raise ErreurMetier('Des articles de cette facture ont déjà été retournés : enregistrez le retour du reste.')
    aid = cx.execute(insert(documents).values(
        societe_id=sid, type='avoir', statut='valide', date=date.today(), client_id=doc['client_id'],
        client_nom=doc['client_nom'], total_ht=doc['total_ht'], total_tva=doc['total_tva'],
        total_ttc=doc['total_ttc'], origine_id=doc_id, cree_par=uid, canal=doc['canal'], lieu_id=doc['lieu_id'],
        note=f'Avoir sur facture {doc["numero"]}' + (f' : {motif}' if motif else ''))).inserted_primary_key[0]
    _ecrire_lignes(cx, aid, [{**{k: l[k] for k in CHAMPS_LIGNE}, 'ligne_origine_id': l['id']} for l in lgs])
    num = _attribuer_numero(cx, sid, aid, 'avoir', date.today())
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut='annule'))
    _sortie_stock(cx, sid, uid, lgs, date.today(), aid, f'Avoir {num}', signe=1, type_='retour', lieu_id=doc['lieu_id'])
    tracer(cx, sid, uid, 'avoir', f'{num} sur {doc["numero"]}')
    return aid


# ---------------------------------------------------------------- trésorerie
def controler_photo(photo):
    """Photo de reçu envoyée par l'écran (déjà réduite) : data URI JPEG ou PNG, 700 Ko au plus."""
    photo = (photo or '').strip()
    if not photo:
        return None
    if not photo.startswith(('data:image/jpeg;base64,', 'data:image/png;base64,')):
        raise ErreurMetier('Photo du reçu : format JPEG ou PNG uniquement.')
    if len(photo) > 950_000:
        raise ErreurMetier('Photo du reçu trop lourde (700 Ko maximum).')
    try:
        octets = base64.b64decode(photo.split(',', 1)[1], validate=True)
    except ValueError:
        octets = b''
    if octets[:4] != b'\x89PNG' and octets[:2] != b'\xff\xd8':
        raise ErreurMetier('Photo du reçu illisible : reprenez-la.')
    return photo


def mouvement(cx, sid, uid, sens, mode, categorie, libelle, montant, d=None, tva=0, document_id=None, tiers='',
              justificatif=None, achat_id=None, paie_id=None, avance_id=None):
    if sens not in ('recette', 'depense') or mode not in MODES_ENC:
        raise ErreurMetier('Mouvement invalide.')
    cats = CATEGORIES_RECETTES if sens == 'recette' else CATEGORIES_DEPENSES
    if categorie not in cats:
        raise ErreurMetier('Choisissez une rubrique.')
    montant = entier(montant)
    if montant <= 0:
        raise ErreurMetier('Le montant doit être positif.')
    d = d or date.today()
    if d > date.today():
        raise ErreurMetier('La date ne peut pas être dans le futur.')
    if mode == 'especes' and _jour_cloture(cx, sid, d):
        raise ErreurMetier(f'La caisse du {d:%d/%m/%Y} est clôturée : saisissez le mouvement à la date du jour.')
    tva = max(0, min(entier(tva), montant))
    for _ in range(5):
        try:
            with cx.begin_nested():
                mid = cx.execute(insert(tresorerie).values(
                    societe_id=sid, numero=_prochaine_piece(cx, sid), date=d, sens=sens, mode=mode, categorie=categorie,
                    libelle=(libelle or cats[categorie])[:300], montant=montant, tva=tva, document_id=document_id,
                    tiers=(tiers or '')[:200], utilisateur_id=uid,
                    justificatif=justificatif or None, achat_id=achat_id, paie_id=paie_id, avance_id=avance_id)).inserted_primary_key[0]
            break
        except IntegrityError:
            continue
    else:
        raise ErreurMetier('Enregistrement impossible, réessayez.')
    tracer(cx, sid, uid, f'{sens}_{mode}', f'{montant} {libelle}')
    return mid


def annuler_mouvement(cx, sid, uid, mid):
    m = cx.execute(select(tresorerie).where(tresorerie.c.id == mid, tresorerie.c.societe_id == sid)).mappings().first()
    if not m or m['annule']:
        raise ErreurMetier('Mouvement introuvable.')
    if m['cloture_id']:
        raise ErreurMetier('Ce mouvement est dans une caisse clôturée : passez une écriture inverse.')
    if m['categorie'] == 'virement_interne':
        raise ErreurMetier('Un virement ne s’annule pas : passez le virement inverse.')
    if m['document_id']:
        # un remboursement annulé redevient un paiement reçu
        signe = -1 if m['sens'] == 'recette' else 1
        cx.execute(update(documents).where(documents.c.id == m['document_id'])
                   .values(paye=documents.c.paye + signe * m['montant']))
    if m['achat_id']:
        cx.execute(update(achats).where(achats.c.id == m['achat_id']).values(paye=achats.c.paye - m['montant']))
    if m['paie_id']:
        cx.execute(update(paies).where(paies.c.id == m['paie_id']).values(paye=paies.c.paye - m['montant']))
    if m['avance_id']:
        from .pilotage import annuler_avance
        annuler_avance(cx, sid, m['avance_id'])
    cx.execute(update(tresorerie).where(tresorerie.c.id == mid).values(annule=True))
    tracer(cx, sid, uid, 'mouvement_annule', f'pièce {m["numero"]} {m["montant"]}')


def encaisser(cx, sid, uid, doc_id, montant, mode, d=None):
    doc, _ = document(cx, sid, doc_id)
    if doc['type'] != 'facture' or doc['statut'] != 'valide':
        raise ErreurMetier('On ne peut encaisser qu’une facture validée.')
    reste = reste_du(doc)
    montant = entier(montant)
    if montant <= 0 or montant > reste:
        raise ErreurMetier(f'Montant à encaisser entre 1 et {reste}.')
    tva = round(doc['total_tva'] * montant / doc['total_ttc']) if doc['total_ttc'] else 0
    mid = mouvement(cx, sid, uid, 'recette', mode, 'ventes', f'Règlement facture {doc["numero"]}', montant, d,
                    tva=tva, document_id=doc_id, tiers=doc['client_nom'])
    cx.execute(update(documents).where(documents.c.id == doc_id).values(paye=documents.c.paye + montant))
    _attribuer_recu(cx, sid, mid, d or date.today())
    return mid


def rembourser(cx, sid, uid, doc, montant, mode, libelle):
    """Argent rendu au client : dépense rattachée au document, dont le total payé diminue d'autant."""
    mid = mouvement(cx, sid, uid, 'depense', mode, 'remboursement_client', libelle, montant, document_id=doc['id'],
                    tiers=doc['client_nom'])
    cx.execute(update(documents).where(documents.c.id == doc['id']).values(paye=documents.c.paye - montant))
    return mid


# ---------------------------------------------------------------- commandes avec acompte
def _commande(cx, sid, doc_id, ouverte=True):
    doc, lgs = document(cx, sid, doc_id)
    if doc['type'] != 'commande' or (ouverte and doc['statut'] not in COMMANDE_OUVERTE):
        raise ErreurMetier('Cette commande est déjà livrée ou annulée.' if doc['type'] == 'commande' else 'Commande introuvable.')
    return doc, lgs


def acompte_commande(cx, sid, uid, doc_id, montant, mode, d=None):
    doc, _ = _commande(cx, sid, doc_id)
    montant, reste = entier(montant), doc['total_ttc'] - doc['paye']
    if montant <= 0 or montant > reste:
        raise ErreurMetier(f'Acompte à encaisser entre 1 et {reste}.')
    tva = round(doc['total_tva'] * montant / doc['total_ttc']) if doc['total_ttc'] else 0
    mid = mouvement(cx, sid, uid, 'recette', mode, 'acompte', f'Acompte commande {doc["numero"]}', montant, d, tva=tva,
                    document_id=doc_id, tiers=doc['client_nom'])
    cx.execute(update(documents).where(documents.c.id == doc_id).values(paye=documents.c.paye + montant))
    _attribuer_recu(cx, sid, mid, d or date.today())
    return mid


def statut_commande(cx, sid, uid, doc_id, statut):
    doc, _ = _commande(cx, sid, doc_id)
    if statut not in COMMANDE_OUVERTE:
        raise ErreurMetier('Changement impossible.')
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut=statut))
    tracer(cx, sid, uid, 'commande_statut', f'{doc["numero"]} {STATUTS_COMMANDE[statut]}')


def livrer_commande(cx, sid, uid, doc_id, solde=0, mode='especes'):
    """Livraison : la facture est créée à ce moment (chiffre d'affaires et sortie de stock), les acomptes la suivent."""
    doc, lgs = _commande(cx, sid, doc_id)
    fid = enregistrer_document(cx, sid, uid, 'facture', doc['client_id'], date.today(),
                               [{k: l[k] for k in CHAMPS_LIGNE} for l in lgs], canal=doc['canal'], livreur=doc['livreur'],
                               lieu_id=doc['lieu_id'], note=f'Commande {doc["numero"]}')
    # la facture revient au vendeur qui a pris la commande
    cx.execute(update(documents).where(documents.c.id == fid).values(origine_id=doc_id, paye=doc['paye'],
                                                                    cree_par=doc['cree_par']))
    num = valider_facture(cx, sid, uid, fid)
    cx.execute(update(tresorerie).where(tresorerie.c.document_id == doc_id, tresorerie.c.societe_id == sid)
               .values(document_id=fid))
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut='livree'))
    tracer(cx, sid, uid, 'commande_livree', f'{doc["numero"]} -> {num}')
    if entier(solde) > 0:
        encaisser(cx, sid, uid, fid, solde, mode)
    return fid


def annuler_commande(cx, sid, uid, doc_id, mode='', motif=''):
    """Annule une commande. Si un acompte a été reçu : remboursé sur le compte `mode`, ou conservé si `mode` est vide."""
    doc, _ = _commande(cx, sid, doc_id)
    if doc['paye'] and mode:
        rembourser(cx, sid, uid, doc, doc['paye'], mode, f'Remboursement acompte {doc["numero"]}')
    suite = '' if not doc['paye'] else ' · acompte remboursé' if mode else ' · acompte conservé'
    note = '\n'.join(x for x in [doc['note'], f'Annulée{suite}' + (f' : {motif}' if motif else '')] if x)
    cx.execute(update(documents).where(documents.c.id == doc_id).values(statut='annulee', note=note))
    tracer(cx, sid, uid, 'commande_annulee', f'{doc["numero"]}{suite} {motif}')


def commandes_en_retard(cx, sid):
    return [dict(r) for r in cx.execute(select(documents).where(
        documents.c.societe_id == sid, documents.c.type == 'commande', documents.c.statut.in_(COMMANDE_OUVERTE),
        documents.c.echeance < date.today()).order_by(documents.c.echeance)).mappings()]


# ---------------------------------------------------------------- retours et échanges
def quantites_retournees(cx, sid, doc_id):
    """{ligne de facture: quantité déjà rendue par le client}."""
    return {k: float(v or 0) for k, v in cx.execute(
        select(lignes.c.ligne_origine_id, func.sum(lignes.c.quantite))
        .select_from(lignes.join(documents, documents.c.id == lignes.c.document_id))
        .where(documents.c.societe_id == sid, documents.c.type == 'avoir', documents.c.origine_id == doc_id,
               lignes.c.ligne_origine_id.isnot(None)).group_by(lignes.c.ligne_origine_id)).all()}


def retour_partiel(cx, sid, uid, doc_id, quantites, remettre_stock=True, motif='', mode='especes'):
    """Le client rend une partie des articles : avoir partiel, imputé d'abord sur le reste dû, le surplus est remboursé.
    quantites : {ligne_id: quantité rendue}. Retourne (avoir, montant remboursé)."""
    doc, lgs = document(cx, sid, doc_id)
    if doc['type'] != 'facture' or doc['statut'] != 'valide':
        raise ErreurMetier('Un retour se fait sur une facture validée.')
    deja, rendues = quantites_retournees(cx, sid, doc_id), []
    for l in lgs:
        q = _nombre(quantites.get(l['id']))
        if q <= 0:
            continue
        possible = l['quantite'] - deja.get(l['id'], 0)
        if q > possible + 1e-9:
            raise ErreurMetier(f'« {l["designation"]} » : {possible:g} au maximum peuvent être retournés.')
        rendues.append({**{k: l[k] for k in CHAMPS_LIGNE}, 'quantite': q, 'ligne_origine_id': l['id']})
    if not rendues:
        raise ErreurMetier('Indiquez la quantité retournée.')
    t = totaux(rendues)
    # le dernier retour solde exactement la facture, sans écart d'arrondi
    ttc = min(t['ttc'], doc['total_ttc'] - (doc['avoir_ttc'] or 0))
    aid = cx.execute(insert(documents).values(
        societe_id=sid, type='avoir', statut='valide', date=date.today(), client_id=doc['client_id'],
        client_nom=doc['client_nom'], total_ht=ttc - t['tva'], total_tva=t['tva'], total_ttc=ttc, origine_id=doc_id,
        cree_par=uid, canal=doc['canal'], lieu_id=doc['lieu_id'],
        note=f'Retour sur facture {doc["numero"]}' + (f' : {motif}' if motif else ''))).inserted_primary_key[0]
    _ecrire_lignes(cx, aid, rendues)
    num = _attribuer_numero(cx, sid, aid, 'avoir', date.today())
    cx.execute(update(documents).where(documents.c.id == doc_id).values(
        avoir_ttc=func.coalesce(documents.c.avoir_ttc, 0) + ttc))
    if remettre_stock:
        _sortie_stock(cx, sid, uid, rendues, date.today(), aid, f'Retour {num}', signe=1, type_='retour',
                      lieu_id=doc['lieu_id'])
    a_rendre = max(0, -(reste_du(doc) - ttc))
    if a_rendre:
        rembourser(cx, sid, uid, doc, a_rendre, mode, f'Remboursement {num} sur {doc["numero"]}')
    tracer(cx, sid, uid, 'retour_client', f'{num} sur {doc["numero"]} {ttc}, remboursé {a_rendre}')
    return aid, a_rendre


def client_comptoir(cx, sid):
    c = cx.execute(select(clients.c.id).where(clients.c.societe_id == sid, clients.c.nom == 'Client comptoir')).scalar()
    return c or cx.execute(insert(clients).values(societe_id=sid, nom='Client comptoir')).inserted_primary_key[0]


def vente_comptoir(cx, sid, uid, lgs, mode, client_id=None, canal='boutique', livreur='', note='',
                   lieu_id=None):
    """Vente immédiate : facture validée + encaissement total + sortie de stock, en une seule action."""
    cid = client_id or client_comptoir(cx, sid)
    fid = enregistrer_document(cx, sid, uid, 'facture', cid, date.today(), lgs, canal=canal, livreur=livreur, note=note,
                               lieu_id=lieu_id)
    cx.execute(update(documents).where(documents.c.id == fid).values(comptoir=True))
    valider_facture(cx, sid, uid, fid)
    doc, _ = document(cx, sid, fid)
    if doc['total_ttc'] > 0:
        encaisser(cx, sid, uid, fid, doc['total_ttc'], mode)
    return fid


# ---------------------------------------------------------------- caisse
def _jour_cloture(cx, sid, d):
    return cx.execute(select(clotures.c.id).where(clotures.c.societe_id == sid, clotures.c.date >= d)).first() is not None


def soldes(cx, sid, jusqua=None):
    q = select(tresorerie.c.mode, tresorerie.c.sens, func.sum(tresorerie.c.montant)).where(
        tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False))
    if jusqua:
        q = q.where(tresorerie.c.date <= jusqua)
    s = {m: 0 for m in MODES_ENC}
    for mode, sens, tot in cx.execute(q.group_by(tresorerie.c.mode, tresorerie.c.sens)):
        s[mode] += (tot or 0) * (1 if sens == 'recette' else -1)
    return s


def cloturer_caisse(cx, sid, uid, compte, note='', d=None):
    """Clôture du jour : compare l'espèce comptée au solde théorique, enregistre l'écart et fige les mouvements."""
    d = d or date.today()
    if _jour_cloture(cx, sid, d):
        raise ErreurMetier('La caisse de ce jour est déjà clôturée.')
    theorique = soldes(cx, sid, d)['especes']
    compte = entier(compte)
    if compte < 0:
        raise ErreurMetier('Le montant compté ne peut pas être négatif.')
    ecart = compte - theorique
    if ecart:
        mouvement(cx, sid, uid, 'recette' if ecart > 0 else 'depense', 'especes', 'ecart_caisse',
                  f'Écart de caisse du {d:%d/%m/%Y}' + (f' ({note})' if note else ''), abs(ecart), d)
    cid = cx.execute(insert(clotures).values(societe_id=sid, date=d, utilisateur_id=uid, solde_theorique=theorique,
                                             solde_compte=compte, ecart=ecart, note=note or '')).inserted_primary_key[0]
    cx.execute(update(tresorerie).where(tresorerie.c.societe_id == sid, tresorerie.c.mode == 'especes',
                                        tresorerie.c.date <= d, tresorerie.c.cloture_id.is_(None)).values(cloture_id=cid))
    tracer(cx, sid, uid, 'cloture_caisse', f'théorique {theorique} compté {compte} écart {ecart}')
    return cid, ecart


# ---------------------------------------------------------------- comptes : virements, rapprochements, compte du gérant
def virement(cx, sid, uid, de, vers, montant, note=''):
    if de == vers or de not in MODES_ENC or vers not in MODES_ENC:
        raise ErreurMetier('Choisissez deux comptes différents.')
    montant = entier(montant)
    if montant <= 0:
        raise ErreurMetier('Le montant doit être positif.')
    dispo = soldes(cx, sid)[de]
    if de != PERSO and montant > dispo:
        raise ErreurMetier(f'Solde insuffisant sur {MODES_ENC[de]} : {dispo} disponibles.')
    lib = f'Virement {MODES_ENC[de]} vers {MODES_ENC[vers]}' + (f' ({note})' if note else '')
    mouvement(cx, sid, uid, 'depense', de, 'virement_interne', lib, montant)
    mouvement(cx, sid, uid, 'recette', vers, 'virement_interne', lib, montant)


def rapprocher(cx, sid, uid, mode, solde_releve, note=''):
    """Compare le solde du kit à celui du relevé. L'écart est conservé, jamais corrigé tout seul."""
    if mode not in MODES or mode == 'especes':
        raise ErreurMetier('Choisissez un compte Mobile Money ou bancaire (les espèces se contrôlent à la clôture).')
    if _nombre(solde_releve, None) is None:
        raise ErreurMetier('Saisissez le solde du relevé.')
    kit, releve = soldes(cx, sid)[mode], entier(solde_releve)
    cx.execute(insert(rapprochements).values(societe_id=sid, date=date.today(), mode=mode, solde_kit=kit, solde_releve=releve,
                                             ecart=releve - kit, note=(note or '')[:300], utilisateur_id=uid))
    tracer(cx, sid, uid, 'rapprochement', f'{MODES[mode]} kit {kit} relevé {releve}')
    return releve - kit


def derniers_rapprochements(cx, sid, n=20):
    return [dict(r) for r in cx.execute(
        select(rapprochements, utilisateurs.c.nom.label('par'))
        .select_from(rapprochements.outerjoin(utilisateurs, utilisateurs.c.id == rapprochements.c.utilisateur_id))
        .where(rapprochements.c.societe_id == sid).order_by(rapprochements.c.id.desc()).limit(n)).mappings()]


def compte_gerant(cx, sid):
    """Apports et prélèvements du gérant, et argent de l'entreprise passé par son compte personnel."""
    def total(cat):
        return int(cx.execute(select(func.coalesce(func.sum(tresorerie.c.montant), 0)).where(
            tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False), tresorerie.c.categorie == cat)).scalar())
    mvts = cx.execute(select(*COLS_TRESO).where(
        tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False),
        tresorerie.c.categorie.in_(('apport', 'prelevement')) | (tresorerie.c.mode == PERSO))
        .order_by(tresorerie.c.date.desc(), tresorerie.c.numero.desc()).limit(40)).mappings().all()
    return {'apports': total('apport'), 'prelevements': total('prelevement'), 'perso': soldes(cx, sid)[PERSO],
            'mouvements': [dict(m) for m in mvts]}


# ---------------------------------------------------------------- demandes au gérant
def creer_demande(cx, sid, uid, type_, titre, detail, montant, contenu):
    did = cx.execute(insert(demandes).values(societe_id=sid, utilisateur_id=uid, type=type_, statut='attente', titre=titre[:200],
                                             detail=detail[:500], montant=montant,
                                             contenu=json.dumps(contenu, ensure_ascii=False))).inserted_primary_key[0]
    tracer(cx, sid, uid, f'demande_{type_}', titre)
    return did


def decider_demande(cx, sid, uid, did, accepter):
    """Accepter exécute l'opération au nom de l'employé ; refuser n'enregistre rien d'autre que la décision."""
    # la mise à jour conditionnelle empêche deux décisions simultanées
    n = cx.execute(update(demandes).where(demandes.c.id == did, demandes.c.societe_id == sid, demandes.c.statut == 'attente')
                   .values(statut='acceptee' if accepter else 'refusee', decide_par=uid, decide_le=datetime.now())).rowcount
    if n != 1:
        raise ErreurMetier('Cette demande a déjà été traitée.')
    dem = dict(cx.execute(select(demandes).where(demandes.c.id == did)).mappings().first())
    tracer(cx, sid, uid, 'demande_' + ('acceptee' if accepter else 'refusee'), dem['titre'])
    if accepter:
        x = json.loads(dem['contenu'])
        if dem['type'] == 'remise':
            fid = vente_comptoir(cx, sid, dem['utilisateur_id'], x['lignes'], x['mode'], canal=x['canal'], livreur=x['livreur'],
                                 note=x['note'], lieu_id=x.get('lieu_id'))
            cx.execute(update(demandes).where(demandes.c.id == did).values(document_id=fid))
        else:
            mouvement(cx, sid, dem['utilisateur_id'], 'depense', x['mode'], x['categorie'], x['libelle'], x['montant'],
                      tva=x['tva'], tiers=x['tiers'], justificatif=x.get('justificatif'))
    return dem


def liste_demandes(cx, sid, uid=None, n=50):
    cols = [c for c in demandes.c if c.name != 'contenu']
    q = (select(*cols, utilisateurs.c.nom.label('par'), demandes.c.contenu.like('%"justificatif": "data:%').label('a_justificatif'))
         .select_from(demandes.outerjoin(utilisateurs, utilisateurs.c.id == demandes.c.utilisateur_id))
         .where(demandes.c.societe_id == sid).order_by(demandes.c.id.desc()).limit(n))
    if uid:
        q = q.where(demandes.c.utilisateur_id == uid)
    return [dict(r) for r in cx.execute(q).mappings()]


# ---------------------------------------------------------------- stocks
def offrir(cx, sid, uid, art_id, quantite, beneficiaire, motif=''):
    """Article offert (cadeau, influenceur, geste commercial) : sort du stock à son coût, sans vente."""
    a = article(cx, sid, art_id)
    q = _nombre(quantite)
    if a['type'] != 'produit' or q <= 0:
        raise ErreurMetier('Choisissez un produit et une quantité.')
    if not (beneficiaire or '').strip():
        raise ErreurMetier('Indiquez à qui l’article est offert.')
    _sortie_stock(cx, sid, uid, [{'article_id': art_id, 'quantite': q}], date.today(), None,
                  (f'Offert à {beneficiaire.strip()}' + (f' : {motif.strip()}' if (motif or '').strip() else ''))[:300], type_='offert')
    tracer(cx, sid, uid, 'article_offert', f'{a["nom"]} x {q:g} à {beneficiaire}')


def _entrer(cx, sid, uid, a, q, cout, libelle, d=None, lieu_id=None, type_='entree'):
    """Entrée en stock à un coût donné : recalcule le coût moyen pondéré."""
    ancien = max(a['stock'], 0)
    bouger(cx, sid, uid, a, q, type_, libelle, d, lieu_id, cout=cout)
    cx.execute(update(articles).where(articles.c.id == a['id']).values(
        cump=(ancien * a['cump'] + q * cout) / (ancien + q), prix_achat=round(cout)))


def entree_stock(cx, sid, uid, art_id, quantite, cout, libelle='', paiement=None, d=None):
    """Entrée (achat) : met à jour le coût moyen pondéré ; enregistre la dépense si payée maintenant."""
    a = article(cx, sid, art_id)
    if a['type'] != 'produit':
        raise ErreurMetier('Les services ne se stockent pas.')
    q, cout = _nombre(quantite), _nombre(cout)
    if q <= 0 or cout < 0:
        raise ErreurMetier('Quantité positive et coût unitaire requis.')
    d = d or date.today()
    _entrer(cx, sid, uid, a, q, cout, libelle or 'Achat', d)
    if paiement in MODES:
        ht = round(q * cout)
        mouvement(cx, sid, uid, 'depense', paiement, rubrique_achat(a), f'Achat {a["nom"]} x {q:g}',
                  ht + round(ht * a['tva']), d, tva=round(ht * a['tva']), tiers=libelle)
    tracer(cx, sid, uid, 'entree_stock', f'{a["nom"]} +{q:g} à {cout:g}')


def rubrique_achat(a):
    return 'achats_matieres' if a.get('nature') in ('matiere', 'emballage') else 'achats_marchandises'


def inventaire(cx, sid, uid, comptes, lieu_id=None):
    """comptes : {article_id: quantité comptée dans le lieu}. Enregistre les écarts et les retourne."""
    ecarts, lieu_id = [], lieu_secondaire(cx, sid, lieu_id)
    for art_id, qc in comptes.items():
        a = article(cx, sid, int(art_id))
        qc = _nombre(qc, None)
        if qc is None or a['type'] != 'produit':
            continue
        if qc < 0:
            raise ErreurMetier(f'« {a["nom"]} » : une quantité comptée ne peut pas être négative.')
        theorique = quantite_lieu(cx, a, lieu_id)
        diff = round(qc - theorique, 6)
        if abs(diff) < 1e-6:
            continue
        bouger(cx, sid, uid, a, diff, 'inventaire', 'Inventaire', lieu_id=lieu_id)
        ecarts.append({'article': a['nom'], 'theorique': theorique, 'compte': qc, 'ecart': diff,
                       'valeur': round(diff * a['cump'])})
    tracer(cx, sid, uid, 'inventaire', f'{len(ecarts)} écart(s)')
    return ecarts


# ---------------------------------------------------------------- livres, TVA, tableau de bord
def periode_mois(mois):
    """'2026-11' -> (date(2026,11,1), date(2026,11,30))."""
    a, m = (int(x) for x in mois.split('-'))
    debut = date(a, m, 1)
    fin = (date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    return debut, fin


def livre(cx, sid, sens, debut, fin):
    q = (select(*COLS_TRESO, utilisateurs.c.nom.label('par'))
         .select_from(tresorerie.outerjoin(utilisateurs, utilisateurs.c.id == tresorerie.c.utilisateur_id))
         .where(tresorerie.c.societe_id == sid, tresorerie.c.date.between(debut, fin), tresorerie.c.annule.is_(False))
         .order_by(tresorerie.c.date, tresorerie.c.numero))
    if sens:
        q = q.where(tresorerie.c.sens == sens, tresorerie.c.categorie != 'virement_interne')
    return [dict(r) for r in cx.execute(q).mappings()]


def tva_periode(cx, sid, debut, fin):
    def somme(type_):
        r = cx.execute(select(func.coalesce(func.sum(documents.c.total_ht), 0), func.coalesce(func.sum(documents.c.total_tva), 0))
                       .where(documents.c.societe_id == sid, documents.c.type == type_,
                              documents.c.statut.in_(('valide', 'annule')), documents.c.numero.isnot(None),
                              documents.c.date.between(debut, fin))).first()
        return int(r[0]), int(r[1])
    fht, ftva = somme('facture')
    aht, atva = somme('avoir')
    deductible = cx.execute(select(func.coalesce(func.sum(tresorerie.c.tva), 0)).where(
        tresorerie.c.societe_id == sid, tresorerie.c.sens == 'depense', tresorerie.c.annule.is_(False),
        tresorerie.c.date.between(debut, fin))).scalar()
    collectee = ftva - atva
    return {'ca_ht': fht - aht, 'collectee': collectee, 'deductible': int(deductible),
            'a_reverser': collectee - int(deductible)}


def cout_ventes(cx, sid, debut, fin):
    """Coût des marchandises vendues (CUMP au moment de la vente), retours d'avoirs déduits."""
    r = cx.execute(select(func.coalesce(func.sum(-stock_mvts.c.quantite * stock_mvts.c.cout_unitaire), 0)).where(
        stock_mvts.c.societe_id == sid, stock_mvts.c.type.in_(('sortie', 'retour')),
        stock_mvts.c.date.between(debut, fin))).scalar()
    return round(r or 0)


def marges_articles(cx, sid, debut, fin):
    vente = func.sum(lignes.c.quantite * lignes.c.prix * (1 - func.coalesce(lignes.c.remise, 0) / 100.0))
    rows = cx.execute(select(lignes.c.article_id, lignes.c.designation, func.sum(lignes.c.quantite), vente)
                      .select_from(lignes.join(documents, documents.c.id == lignes.c.document_id))
                      .where(documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.statut == 'valide',
                             documents.c.date.between(debut, fin))
                      .group_by(lignes.c.article_id, lignes.c.designation)).all()
    couts = dict(cx.execute(select(stock_mvts.c.article_id, func.sum(-stock_mvts.c.quantite * stock_mvts.c.cout_unitaire))
                            .where(stock_mvts.c.societe_id == sid, stock_mvts.c.type.in_(('sortie', 'retour')),
                                   stock_mvts.c.date.between(debut, fin))
                            .group_by(stock_mvts.c.article_id)).all())
    # retours partiels : l'avoir se déduit de la facture d'origine, restée valide
    f0 = documents.alias('f0')
    rendus = {(a, d): (q, ca) for a, d, q, ca in cx.execute(
        select(lignes.c.article_id, lignes.c.designation, func.sum(lignes.c.quantite), vente)
        .select_from(lignes.join(documents, documents.c.id == lignes.c.document_id).join(f0, f0.c.id == documents.c.origine_id))
        .where(documents.c.societe_id == sid, documents.c.type == 'avoir', f0.c.statut == 'valide',
               documents.c.date.between(debut, fin)).group_by(lignes.c.article_id, lignes.c.designation)).all()}
    out = []
    for art_id, des, q, ca in rows:
        rq, rca = rendus.get((art_id, des), (0, 0))
        q, ca = q - (rq or 0), (ca or 0) - (rca or 0)
        ca = round(ca or 0)
        c = round(couts.get(art_id) or 0) if art_id else 0
        out.append({'article_id': art_id, 'designation': des, 'quantite': q, 'ca': ca, 'cout': c, 'marge': ca - c,
                    'taux': (ca - c) / ca if ca else 0})
    return sorted(out, key=lambda x: -x['marge'])


def tableau_de_bord(cx, sid, mois):
    debut, fin = periode_mois(mois)
    tva = tva_periode(cx, sid, debut, fin)
    tot = lambda sens: int(cx.execute(select(func.coalesce(func.sum(tresorerie.c.montant), 0)).where(
        tresorerie.c.societe_id == sid, tresorerie.c.sens == sens, tresorerie.c.annule.is_(False),
        tresorerie.c.categorie.notin_(HORS_ACTIVITE), tresorerie.c.date.between(debut, fin))).scalar())
    impayes = cx.execute(select(documents.c.id, documents.c.numero, documents.c.client_nom, documents.c.date,
                                documents.c.echeance, RESTE.label('reste'))
                         .where(documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.statut == 'valide',
                                RESTE > 0).order_by(documents.c.date)).mappings().all()
    alertes = cx.execute(select(articles.c.id, articles.c.nom, articles.c.stock, articles.c.seuil_alerte, articles.c.unite)
                         .where(articles.c.societe_id == sid, EN_ALERTE)).mappings().all()
    ecarts = cx.execute(select(clotures.c.date, clotures.c.ecart, utilisateurs.c.nom)
                        .select_from(clotures.outerjoin(utilisateurs, utilisateurs.c.id == clotures.c.utilisateur_id))
                        .where(clotures.c.societe_id == sid, clotures.c.date.between(debut, fin), clotures.c.ecart != 0)
                        .order_by(clotures.c.date.desc())).mappings().all()
    par_vendeur = cx.execute(select(utilisateurs.c.nom, func.count(documents.c.id), func.sum(documents.c.total_ttc - func.coalesce(documents.c.avoir_ttc, 0)))
                             .select_from(documents.join(utilisateurs, utilisateurs.c.id == documents.c.cree_par))
                             .where(documents.c.societe_id == sid, documents.c.type == 'facture',
                                    documents.c.statut == 'valide', documents.c.date.between(debut, fin))
                             .group_by(utilisateurs.c.nom)).all()
    valeur_stock = cx.execute(select(func.coalesce(func.sum(articles.c.stock * articles.c.cump), 0)).where(
        articles.c.societe_id == sid, articles.c.type == 'produit', articles.c.stock > 0)).scalar()
    cv = cout_ventes(cx, sid, debut, fin)
    return {'mois': mois, 'debut': debut, 'fin': fin, 'ca_ht': tva['ca_ht'], 'tva': tva,
            'recettes': tot('recette'), 'depenses': tot('depense'), 'soldes': soldes(cx, sid),
            'impayes': [dict(i) for i in impayes], 'total_impayes': sum(i['reste'] for i in impayes),
            'retards': commandes_en_retard(cx, sid),
            'demandes': [d for d in liste_demandes(cx, sid) if d['statut'] == 'attente'],
            'alertes': [dict(a) for a in alertes], 'ecarts': [dict(e) for e in ecarts],
            'par_vendeur': [{'nom': n, 'nb': c, 'total': int(t or 0)} for n, c, t in par_vendeur],
            'cout_ventes': cv, 'marge': tva['ca_ht'] - cv, 'valeur_stock': round(valeur_stock or 0)}


# ---------------------------------------------------------------- données des graphiques
JOURS = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']


def _somme(cx, sid, sens, debut, fin):
    return int(cx.execute(select(func.coalesce(func.sum(tresorerie.c.montant), 0)).where(
        tresorerie.c.societe_id == sid, tresorerie.c.sens == sens, tresorerie.c.annule.is_(False),
        tresorerie.c.categorie.notin_(HORS_ACTIVITE), tresorerie.c.date.between(debut, fin))).scalar())


def serie_jours(cx, sid, fin, n=7):
    """Recettes et dépenses des n derniers jours jusqu'à `fin` inclus."""
    debut = fin - timedelta(days=n - 1)
    rows = cx.execute(select(tresorerie.c.date, tresorerie.c.sens, func.sum(tresorerie.c.montant))
                      .where(tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False),
                             tresorerie.c.categorie.notin_(HORS_ACTIVITE), tresorerie.c.date.between(debut, fin))
                      .group_by(tresorerie.c.date, tresorerie.c.sens)).all()
    par = {}
    for d, sens, t in rows:
        par[(d if isinstance(d, date) else date.fromisoformat(str(d)), sens)] = int(t or 0)
    out = []
    for i in range(n):
        d = debut + timedelta(days=i)
        out.append({'date': d, 'jour': JOURS[d.weekday()], 'recettes': par.get((d, 'recette'), 0),
                    'depenses': par.get((d, 'depense'), 0)})
    return out


def depenses_par_rubrique(cx, sid, debut, fin):
    rows = cx.execute(select(tresorerie.c.categorie, func.sum(tresorerie.c.montant))
                      .where(tresorerie.c.societe_id == sid, tresorerie.c.sens == 'depense',
                             tresorerie.c.annule.is_(False), tresorerie.c.categorie != 'virement_interne', tresorerie.c.date.between(debut, fin))
                      .group_by(tresorerie.c.categorie)).all()
    total = sum(int(t or 0) for _, t in rows)
    out = sorted(({'categorie': CATEGORIES_DEPENSES.get(c, c), 'montant': int(t or 0)} for c, t in rows),
                 key=lambda x: -x['montant'])
    if len(out) > 5:  # 5 premières rubriques + « Autres »
        out = out[:5] + [{'categorie': 'Autres', 'montant': sum(x['montant'] for x in out[5:])}]
    for x in out:
        x['part'] = x['montant'] / total if total else 0
    return out, total


def derniers_mouvements(cx, sid, n=7):
    return [dict(r) for r in cx.execute(
        select(tresorerie.c.id, tresorerie.c.date, tresorerie.c.sens, tresorerie.c.mode, tresorerie.c.libelle,
               tresorerie.c.tiers, tresorerie.c.montant, tresorerie.c.categorie)
        .where(tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False))
        .order_by(tresorerie.c.date.desc(), tresorerie.c.numero.desc()).limit(n)).mappings()]


def echelle_ronde(v):
    """Plus petite graduation « ronde » (1, 2, 2,5, 5 × 10^n) supérieure ou égale à v, pour l'axe du graphique."""
    if v <= 0:
        return 1000
    p = 10 ** (len(str(int(v))) - 1)
    for m in (1, 2, 2.5, 5, 10):
        if m * p >= v:
            return int(m * p)
    return int(10 * p)


MOIS_FR = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre',
           'novembre', 'décembre']


def options_mois(selection, n=18):
    """Les n derniers mois (plus le mois choisi s'il est plus ancien), libellés en français."""
    d = date.today().replace(day=1)
    out = []
    for _ in range(n):
        out.append((d.strftime('%Y-%m'), f'{MOIS_FR[d.month - 1].capitalize()} {d.year}'))
        d = (d - timedelta(days=1)).replace(day=1)
    if selection not in [o[0] for o in out]:
        a, m = (int(x) for x in selection.split('-'))
        out.append((selection, f'{MOIS_FR[m - 1].capitalize()} {a}'))
    return out


def variation(actuel, precedent):
    """Variation relative, ou None s'il n'y a pas de base de comparaison."""
    return (actuel - precedent) / precedent if precedent else None


def complements_tableau(cx, sid, tb):
    """Ajoute au tableau de bord : série 7 jours, comparaison au mois précédent, rubriques, jauge d'encaissement."""
    debut, fin = tb['debut'], tb['fin']
    jour_ref = min(fin, date.today())
    tb['serie'] = serie_jours(cx, sid, jour_ref)
    tb['max_serie'] = echelle_ronde(max([0] + [max(j['recettes'], j['depenses']) for j in tb['serie']]))
    p_fin = debut - timedelta(days=1)
    p_debut = p_fin.replace(day=1)
    if debut <= date.today() < fin:
        # mois en cours : on compare à la même période du mois précédent (du 1er au même jour)
        p_fin = min(p_debut + (date.today() - debut), p_fin)
        tb['comparaison'] = f'vs même période de {MOIS_FR[p_debut.month - 1]}'
    else:
        tb['comparaison'] = f'vs {MOIS_FR[p_debut.month - 1]}'
    ca_prec = tva_periode(cx, sid, p_debut, p_fin)['ca_ht']
    tb['var'] = {'ca': variation(tb['ca_ht'], ca_prec),
                 'recettes': variation(tb['recettes'], _somme(cx, sid, 'recette', p_debut, p_fin)),
                 'depenses': variation(tb['depenses'], _somme(cx, sid, 'depense', p_debut, p_fin))}
    tb['rubriques'], tb['total_depenses_rub'] = depenses_par_rubrique(cx, sid, debut, fin)
    tb['mouvements'] = derniers_mouvements(cx, sid)
    facture_ttc = int(cx.execute(select(func.coalesce(func.sum(
        documents.c.total_ttc - func.coalesce(documents.c.avoir_ttc, 0)), 0)).where(
        documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.statut == 'valide',
        documents.c.date.between(debut, fin))).scalar())
    paye = int(cx.execute(select(func.coalesce(func.sum(documents.c.paye), 0)).where(
        documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.statut == 'valide',
        documents.c.date.between(debut, fin))).scalar())
    tb['taux_encaissement'] = paye / facture_ttc if facture_ttc else None
    tb['facture_ttc'] = facture_ttc
    tb['taux_marge'] = tb['marge'] / tb['ca_ht'] if tb['ca_ht'] else None
    return tb


# ---------------------------------------------------------------- page « Contrôles »
def remises_accordees(cx, sid, debut, fin):
    """Lignes vendues avec remise, et ce que chacune a fait perdre (HT)."""
    fac = [documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.date.between(debut, fin)]
    remises = []
    for r in cx.execute(select(documents.c.id, documents.c.numero, documents.c.date, documents.c.client_nom, documents.c.note,
                               utilisateurs.c.nom.label('par'), lignes.c.designation, lignes.c.quantite, lignes.c.prix,
                               lignes.c.remise)
                        .select_from(lignes.join(documents, documents.c.id == lignes.c.document_id)
                                     .outerjoin(utilisateurs, utilisateurs.c.id == documents.c.cree_par))
                        .where(*fac, documents.c.statut == 'valide', lignes.c.remise > 0)
                        .order_by(documents.c.date.desc(), documents.c.id.desc())).mappings():
        brut = arrondi(r['quantite'] * r['prix'])
        remises.append({**r, 'manque': brut - calcul_ligne(r['quantite'], r['prix'], r['remise'], 0)[0]})
    return remises


def ca_par_canal(cx, sid, debut, fin):
    # canaux : factures moins avoirs, comme le chiffre d'affaires du tableau de bord
    ca = {k: 0 for k in CANAUX}
    nb = {k: 0 for k in CANAUX}
    for type_, canal, n, ht in cx.execute(
            select(documents.c.type, documents.c.canal, func.count(documents.c.id), func.sum(documents.c.total_ht))
            .where(documents.c.societe_id == sid, documents.c.type.in_(('facture', 'avoir')),
                   documents.c.statut.in_(('valide', 'annule')), documents.c.numero.isnot(None),
                   documents.c.date.between(debut, fin)).group_by(documents.c.type, documents.c.canal)):
        k = canal if canal in CANAUX else 'boutique'
        ca[k] += int(ht or 0) * (1 if type_ == 'facture' else -1)
        nb[k] += n if type_ == 'facture' else 0
    return sorted(({'canal': CANAUX[k], 'ca': ca[k], 'nb': nb[k]} for k in CANAUX if nb[k] or ca[k]), key=lambda x: -x['ca'])


def controles(cx, sid, debut, fin, seuil_justificatif=0):
    """Tout ce que le gérant doit relire chaque mois : remises, cadeaux, retours, livraisons, canaux, écarts, justificatifs."""
    fac = [documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.date.between(debut, fin)]
    remises = remises_accordees(cx, sid, debut, fin)
    offerts = [{**r, 'valeur': round(-r['quantite'] * (r['cout_unitaire'] or 0))} for r in cx.execute(
        select(stock_mvts.c.date, stock_mvts.c.quantite, stock_mvts.c.cout_unitaire, stock_mvts.c.libelle, articles.c.nom,
               utilisateurs.c.nom.label('par'))
        .select_from(stock_mvts.join(articles, articles.c.id == stock_mvts.c.article_id)
                     .outerjoin(utilisateurs, utilisateurs.c.id == stock_mvts.c.utilisateur_id))
        .where(stock_mvts.c.societe_id == sid, stock_mvts.c.type == 'offert', stock_mvts.c.date.between(debut, fin))
        .order_by(stock_mvts.c.id.desc())).mappings()]
    retours = [dict(r) for r in cx.execute(
        select(documents.c.id, documents.c.numero, documents.c.date, documents.c.client_nom, documents.c.total_ttc, documents.c.note)
        .where(documents.c.societe_id == sid, documents.c.type == 'avoir', documents.c.date.between(debut, fin))
        .order_by(documents.c.id.desc())).mappings()]
    canaux = ca_par_canal(cx, sid, debut, fin)
    # livraisons : facturé aux clients / payé aux livreurs
    livreurs = {}
    for nom, q, prix, remise, tva in cx.execute(
            select(documents.c.livreur, lignes.c.quantite, lignes.c.prix, lignes.c.remise, lignes.c.tva)
            .select_from(lignes.join(documents, documents.c.id == lignes.c.document_id))
            .where(*fac, documents.c.statut == 'valide', lignes.c.nature == 'livraison')):
        x = livreurs.setdefault((nom or '').strip().lower(), {'nom': (nom or '').strip() or 'Sans livreur', 'nb': 0, 'facture': 0, 'paye': 0})
        x['nb'] += 1
        x['facture'] += sum(calcul_ligne(q, prix, remise, tva))
    for tiers, m in cx.execute(select(tresorerie.c.tiers, tresorerie.c.montant).where(
            tresorerie.c.societe_id == sid, tresorerie.c.annule.is_(False), tresorerie.c.categorie == 'livraison',
            tresorerie.c.date.between(debut, fin))):
        x = livreurs.setdefault((tiers or '').strip().lower(), {'nom': (tiers or '').strip() or 'Sans livreur', 'nb': 0, 'facture': 0, 'paye': 0})
        x['paye'] += m
    ecarts = [dict(r) for r in cx.execute(
        select(clotures.c.date, clotures.c.ecart, clotures.c.note, utilisateurs.c.nom.label('par'))
        .select_from(clotures.outerjoin(utilisateurs, utilisateurs.c.id == clotures.c.utilisateur_id))
        .where(clotures.c.societe_id == sid, clotures.c.date.between(debut, fin), clotures.c.ecart != 0)).mappings()]
    ecarts = [{**e, 'compte': 'Caisse (espèces)'} for e in ecarts]
    # seul le dernier rapprochement du mois compte : un écart corrigé puis revérifié disparaît de la liste
    derniers = {}
    for r in derniers_rapprochements(cx, sid, 200):
        if debut <= r['date'] <= fin:
            derniers.setdefault(r['mode'], r)
    ecarts += [{**r, 'compte': MODES.get(r['mode'], r['mode'])} for r in derniers.values() if r['ecart']]
    sans = []
    if seuil_justificatif:
        sans = [m for m in livre(cx, sid, 'depense', debut, fin)
                if m['montant'] >= seuil_justificatif and not m['a_justificatif'] and m['categorie'] not in SANS_JUSTIFICATIF]
    perso = [m for m in livre(cx, sid, 'recette', debut, fin) if m['mode'] == PERSO]
    livr = sorted(livreurs.values(), key=lambda x: -x['facture'])
    return {'remises': remises, 'total_remises': sum(r['manque'] for r in remises),
            'offerts': offerts, 'total_offerts': sum(o['valeur'] for o in offerts),
            'retours': retours, 'total_retours': sum(r['total_ttc'] for r in retours),
            'canaux': canaux, 'livreurs': livr, 'liv_facture': sum(x['facture'] for x in livr), 'liv_paye': sum(x['paye'] for x in livr),
            'ecarts': sorted(ecarts, key=lambda e: e['date'], reverse=True), 'sans_justificatif': sans,
            'perso': perso, 'total_perso': sum(m['montant'] for m in perso)}
