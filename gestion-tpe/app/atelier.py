"""Option « Atelier » : lieux et transferts, dépôt-vente, fournisseurs et achats, fiches techniques, ordres de fabrication,
variantes, réapprovisionnement et ancienneté du stock.

Mêmes règles que metier.py : `cx` est dans une transaction, `sid` filtre chaque lecture et chaque écriture.
"""
import math
from datetime import date, timedelta

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from . import metier
from .db import (achat_lignes, achats, articles, artisans, clients, documents, fiche_lignes, fiches, fournisseurs, lieux, ordre_lignes,
                 ordres, prix_fournisseurs, reception_lignes, receptions, societes, stock_lieux, stock_mvts, transfert_lignes,
                 transferts, utilisateurs)
from .pdf import unites
from .metier import ErreurMetier, _nombre, arrondi, article, bouger, entier, lieu_secondaire, prix_courant, quantite_lieu, tracer

TYPES_LIEU = {'magasin': 'Magasin', 'atelier': 'Atelier', 'showroom': 'Show-room ou boutique', 'depot': 'Dépôt chez un partenaire',
              'defectueux': 'Articles défectueux'}
STATUTS_ACHAT = {'a_valider': 'À valider', 'commande': 'Commandé', 'partielle': 'Reçu en partie', 'recue': 'Reçu',
                 'close': 'Clos, reçu en partie', 'annulee': 'Annulé'}
ACHAT_OUVERT = ('commande', 'partielle')
STATUTS_ORDRE = {'prevu': 'Prévu', 'en_cours': 'En fabrication', 'termine': 'Terminé', 'annule': 'Annulé'}
ORDRE_OUVERT = ('prevu', 'en_cours')


# ---------------------------------------------------------------- outils
def _un(cx, t, sid, id_, message):
    r = cx.execute(select(t).where(t.c.id == entier(id_), t.c.societe_id == sid)).mappings().first()
    if not r:
        raise ErreurMetier(message)
    return dict(r)


def _numeroter(cx, t, sid, id_, prefixe, d):
    prefixe = f'{prefixe}-{d.year}-'
    for _ in range(5):
        nums = cx.execute(select(t.c.numero).where(t.c.societe_id == sid, t.c.numero.like(prefixe + '%'))).scalars().all()
        num = f'{prefixe}{max((int(n.rsplit("-", 1)[1]) for n in nums), default=0) + 1:04d}'
        try:
            with cx.begin_nested():
                cx.execute(update(t).where(t.c.id == id_).values(numero=num))
            return num
        except IntegrityError:
            continue
    raise ErreurMetier('Numérotation impossible, réessayez.')


def _quantites(brutes, message):
    """[(article_id, quantité)] sans doublon, à partir de la saisie ; les lignes vides sont ignorées."""
    out = {}
    for aid, q in brutes:
        aid, q = entier(aid), _nombre(q)
        if q < 0:
            raise ErreurMetier('Une quantité ne peut pas être négative.')
        if aid and q > 0:
            out[aid] = out.get(aid, 0) + q
    if not out:
        raise ErreurMetier(message)
    return list(out.items())


def _stockable(cx, sid, aid):
    a = article(cx, sid, aid)
    if a['type'] != 'produit':
        raise ErreurMetier(f'« {a["nom"]} » est un service : il ne se stocke pas.')
    if a['est_modele']:
        raise ErreurMetier(f'« {a["nom"]} » est un modèle : choisissez une de ses tailles ou couleurs.')
    return a


def code_article(a):
    """Code imprimé sur l'étiquette : celui de l'entreprise (ou du fabricant), sinon un code du kit."""
    return a['code'] or f'KG{a["id"]:06d}'


# ---------------------------------------------------------------- option et lieux
def activer(cx, sid, uid, oui, reception_separee=True, cout_horaire=0):
    avant = cx.execute(select(societes.c.reception_separee).where(societes.c.id == sid)).scalar()
    cx.execute(update(societes).where(societes.c.id == sid).values(
        atelier=oui, reception_separee=reception_separee, cout_horaire=max(entier(cout_horaire), 0)))
    if oui and not cx.execute(select(lieux.c.id).where(lieux.c.societe_id == sid)).first():
        cx.execute(insert(lieux), [
            {'societe_id': sid, 'nom': 'Magasin', 'type': 'magasin', 'principal': True},
            {'societe_id': sid, 'nom': 'Défectueux', 'type': 'defectueux', 'principal': False}])
    tracer(cx, sid, uid, 'option_atelier', 'activée' if oui else 'désactivée')
    if bool(avant) != reception_separee:
        tracer(cx, sid, uid, 'regle_achats', 'règle « commander, recevoir et payer : pas la même personne » ' + ('activée' if reception_separee else 'désactivée'))


def liste_lieux(cx, sid, types=None, actifs=True):
    q = select(lieux).where(lieux.c.societe_id == sid).order_by(lieux.c.principal.desc(), lieux.c.type == 'defectueux', lieux.c.nom)
    if types:
        q = q.where(lieux.c.type.in_(types))
    if actifs:
        q = q.where(lieux.c.actif.is_(True))
    return [dict(l) for l in cx.execute(q).mappings()]


def lieux_de_vente(cx, sid):
    """Lieux de l'entreprise d'où l'on peut vendre (ni partenaire, ni défectueux)."""
    return liste_lieux(cx, sid, ('magasin', 'atelier', 'showroom'))


def enregistrer_lieu(cx, sid, uid, f, lieu_id=None):
    nom, type_ = (f.get('nom') or '').strip()[:120], f.get('type')
    if not nom:
        raise ErreurMetier('Donnez un nom au lieu.')
    vals = dict(nom=nom, responsable=(f.get('responsable') or '').strip()[:120], telephone=(f.get('telephone') or '').strip()[:60])
    if lieu_id:
        l = _un(cx, lieux, sid, lieu_id, 'Lieu introuvable.')
        type_ = l['type']
    elif type_ not in ('magasin', 'atelier', 'showroom', 'depot'):
        raise ErreurMetier('Choisissez le type de lieu.')
    if type_ == 'depot':
        vals['commission'] = _nombre(f.get('commission'))
        if not 0 <= vals['commission'] < 100:
            raise ErreurMetier('La commission doit être entre 0 et 99 %.')
    if lieu_id:
        cx.execute(update(lieux).where(lieux.c.id == lieu_id).values(**vals))
        if l['client_id']:
            cx.execute(update(clients).where(clients.c.id == l['client_id'], clients.c.societe_id == sid).values(
                nom=nom, telephone=vals['telephone']))
    else:
        if type_ == 'depot':
            vals['client_id'] = cx.execute(insert(clients).values(societe_id=sid, nom=nom, telephone=vals['telephone'])).inserted_primary_key[0]
        lieu_id = cx.execute(insert(lieux).values(societe_id=sid, type=type_, principal=False, **vals)).inserted_primary_key[0]
    tracer(cx, sid, uid, 'lieu_enregistre', nom)
    return lieu_id


def fermer_lieu(cx, sid, uid, lieu_id):
    l = _un(cx, lieux, sid, lieu_id, 'Lieu introuvable.')
    if l['principal'] or l['type'] == 'defectueux':
        raise ErreurMetier('Ce lieu ne peut pas être fermé.')
    if cx.execute(select(stock_lieux.c.id).where(stock_lieux.c.lieu_id == l['id'], func.abs(stock_lieux.c.quantite) > 1e-6)).first():
        raise ErreurMetier(f'« {l["nom"]} » contient encore du stock : transférez-le d’abord.')
    if cx.execute(select(ordres.c.id).where(ordres.c.societe_id == sid, ordres.c.statut.in_(ORDRE_OUVERT),
                                            (ordres.c.lieu_id == l['id']) | (ordres.c.lieu_entree_id == l['id']))).first() \
            or cx.execute(select(achats.c.id).where(achats.c.societe_id == sid, achats.c.lieu_id == l['id'],
                                                    achats.c.statut.in_(('a_valider', *ACHAT_OUVERT)))).first():
        raise ErreurMetier(f'Un achat ou une fabrication en cours utilise encore « {l["nom"]} ».')
    cx.execute(update(lieux).where(lieux.c.id == l['id']).values(actif=False))
    tracer(cx, sid, uid, 'lieu_ferme', l['nom'])


def stocks_par_lieu(cx, sid):
    """{article_id: {lieu_id: quantité}} pour les lieux secondaires."""
    out = {}
    for aid, lid, q in cx.execute(select(stock_lieux.c.article_id, stock_lieux.c.lieu_id, stock_lieux.c.quantite)
                                  .where(stock_lieux.c.societe_id == sid)):
        if abs(q) > 1e-6:
            out.setdefault(aid, {})[lid] = q
    return out


def contenu_lieu(cx, sid, lieu):
    """Articles présents dans un lieu, avec leur valeur au coût et au prix de vente."""
    par = stocks_par_lieu(cx, sid)
    out = []
    for a in cx.execute(select(articles).where(articles.c.societe_id == sid, articles.c.type == 'produit')
                        .order_by(articles.c.nom)).mappings():
        ailleurs = par.get(a['id'], {})
        q = round(a['stock'] - sum(ailleurs.values()), 6) if lieu['principal'] else ailleurs.get(lieu['id'], 0)
        if abs(q) > 1e-6:
            pv = prix_courant(a)
            out.append({**a, 'quantite': q, 'valeur': round(q * a['cump']), 'valeur_vente': round(q * (pv + arrondi(pv * a['tva'])))})
    return out


# ---------------------------------------------------------------- transferts
def transferer(cx, sid, uid, de_id, vers_id, brutes, note=''):
    """Déplace du stock d'un lieu à l'autre. Le total ne change pas ; le bon numéroté sert de liste de colisage."""
    de, vers = (_un(cx, lieux, sid, x, 'Choisissez le lieu de départ et le lieu d’arrivée.') for x in (de_id, vers_id))
    if de['id'] == vers['id']:
        raise ErreurMetier('Choisissez deux lieux différents.')
    if not vers['actif']:
        raise ErreurMetier(f'« {vers["nom"]} » est fermé.')
    qs = _quantites(brutes, 'Indiquez au moins un article et sa quantité.')
    tid = cx.execute(insert(transferts).values(societe_id=sid, date=date.today(), de_id=de['id'], vers_id=vers['id'],
                                               note=(note or '').strip()[:500], utilisateur_id=uid)).inserted_primary_key[0]
    num = _numeroter(cx, transferts, sid, tid, 'T', date.today())
    for aid, q in qs:
        a = _stockable(cx, sid, aid)
        bouger(cx, sid, uid, a, -q, 'transfert', f'{num} vers {vers["nom"]}', lieu_id=lieu_secondaire(cx, sid, de['id']))
        bouger(cx, sid, uid, a, q, 'transfert', f'{num} depuis {de["nom"]}', lieu_id=lieu_secondaire(cx, sid, vers['id']))
        cx.execute(insert(transfert_lignes).values(societe_id=sid, transfert_id=tid, article_id=aid, quantite=q))
    tracer(cx, sid, uid, 'transfert', f'{num} {de["nom"]} vers {vers["nom"]}')
    return tid, num


def transfert(cx, sid, tid):
    t = _un(cx, transferts, sid, tid, 'Transfert introuvable.')
    t['de'] = _un(cx, lieux, sid, t['de_id'], 'Lieu introuvable.')
    t['vers'] = _un(cx, lieux, sid, t['vers_id'], 'Lieu introuvable.')
    t['par'] = cx.execute(select(utilisateurs.c.nom).where(utilisateurs.c.id == t['utilisateur_id'])).scalar() or ''
    t['lignes'] = [dict(r) for r in cx.execute(
        select(transfert_lignes.c.quantite, articles).join(articles, articles.c.id == transfert_lignes.c.article_id)
        .where(transfert_lignes.c.transfert_id == t['id']).order_by(articles.c.nom)).mappings()]
    return t


def liste_transferts(cx, sid, lieu_id=None, n=30):
    de, vers = lieux.alias('de'), lieux.alias('vers')
    pieces = select(func.sum(transfert_lignes.c.quantite)).where(transfert_lignes.c.transfert_id == transferts.c.id).scalar_subquery()
    q = (select(transferts, de.c.nom.label('de_nom'), vers.c.nom.label('vers_nom'), utilisateurs.c.nom.label('par'), pieces.label('pieces'))
         .select_from(transferts.join(de, de.c.id == transferts.c.de_id).join(vers, vers.c.id == transferts.c.vers_id)
                      .outerjoin(utilisateurs, utilisateurs.c.id == transferts.c.utilisateur_id))
         .where(transferts.c.societe_id == sid).order_by(transferts.c.id.desc()).limit(n))
    if lieu_id:
        q = q.where((transferts.c.de_id == lieu_id) | (transferts.c.vers_id == lieu_id))
    return [dict(r) for r in cx.execute(q).mappings()]


def declarer_perte(cx, sid, uid, art_id, quantite, motif, lieu_id=None):
    """Sort définitivement des articles perdus ou détruits, à leur coût."""
    a, q = _stockable(cx, sid, art_id), _nombre(quantite)
    if q <= 0 or not (motif or '').strip():
        raise ErreurMetier('Indiquez la quantité et la raison.')
    bouger(cx, sid, uid, a, -q, 'perte', motif.strip(), lieu_id=lieu_secondaire(cx, sid, lieu_id))
    tracer(cx, sid, uid, 'perte_stock', f'{a["nom"]} x {q:g} : {motif}')


# ---------------------------------------------------------------- dépôt-vente
def ventes_depot(cx, sid, uid, lieu_id, brutes):
    """Le partenaire déclare ses ventes : facture à son nom, au prix de vente moins sa commission.
    La vente n'existe qu'à ce moment ; l'envoi chez le partenaire n'était qu'un transfert."""
    l = _un(cx, lieux, sid, lieu_id, 'Dépôt introuvable.')
    if l['type'] != 'depot':
        raise ErreurMetier('Ce lieu n’est pas un dépôt-vente.')
    lgs, plein = [], []
    for i, (aid, q) in enumerate(_quantites(brutes, 'Indiquez les quantités vendues par le partenaire.')):
        a = _stockable(cx, sid, aid)
        dispo = quantite_lieu(cx, a, l['id'])
        if q > dispo + 1e-6:
            raise ErreurMetier(f'« {a["nom"]} » : le partenaire n’en détient que {dispo:g}.')
        base = {'article_id': aid, 'designation': a['nom'], 'quantite': q, 'remise': 0, 'tva': a['tva'], 'ordre': i, 'nature': ''}
        plein.append({**base, 'prix': prix_courant(a)})
        lgs.append({**base, 'prix': arrondi(prix_courant(a) * (1 - l['commission'] / 100))})
    note = f'Dépôt-vente : prix de vente moins la commission de {l["commission"]:g} %'.replace('.', ',')
    fid = metier.enregistrer_document(cx, sid, uid, 'facture', l['client_id'], date.today(), lgs, note=note, echeance=date.today(),
                                      canal='partenaire', lieu_id=l['id'])
    commission = metier.totaux(plein)['ttc'] - metier.totaux(lgs)['ttc']
    cx.execute(update(documents).where(documents.c.id == fid).values(commission=commission))
    metier.valider_facture(cx, sid, uid, fid)
    return fid


def factures_depot(cx, sid, lieu_id):
    return [dict(r) for r in cx.execute(select(documents).where(
        documents.c.societe_id == sid, documents.c.type == 'facture', documents.c.lieu_id == lieu_id,
        documents.c.statut == 'valide').order_by(documents.c.id.desc())).mappings()]


# ---------------------------------------------------------------- fournisseurs
def enregistrer_fournisseur(cx, sid, uid, f, fid=None):
    vals = {k: (f.get(k) or '').strip()[:n] for k, n in (('nom', 200), ('telephone', 60), ('email', 160), ('adresse', 300),
                                                         ('niu', 80), ('note', 500))}
    if not vals['nom']:
        raise ErreurMetier('Le nom du fournisseur est obligatoire.')
    if fid:
        _un(cx, fournisseurs, sid, fid, 'Fournisseur introuvable.')
        cx.execute(update(fournisseurs).where(fournisseurs.c.id == fid).values(**vals))
    else:
        fid = cx.execute(insert(fournisseurs).values(societe_id=sid, **vals)).inserted_primary_key[0]
    tracer(cx, sid, uid, 'fournisseur_enregistre', vals['nom'])
    return fid


def liste_fournisseurs(cx, sid):
    du = dict(cx.execute(select(achats.c.fournisseur_id, func.sum(achats.c.recu_ttc - achats.c.paye))
                         .where(achats.c.societe_id == sid).group_by(achats.c.fournisseur_id)).all())
    return [{**f, 'du': int(du.get(f['id']) or 0)} for f in cx.execute(
        select(fournisseurs).where(fournisseurs.c.societe_id == sid, fournisseurs.c.actif.is_(True)).order_by(fournisseurs.c.nom)).mappings()]


def noter_prix(cx, sid, fid, art_id, prix, source='Prix proposé'):
    _un(cx, fournisseurs, sid, fid, 'Fournisseur introuvable.')
    a, prix = _stockable(cx, sid, entier(art_id)), entier(prix)
    if prix <= 0:
        raise ErreurMetier('Indiquez le prix du fournisseur.')
    cx.execute(insert(prix_fournisseurs).values(societe_id=sid, fournisseur_id=fid, article_id=a['id'], date=date.today(), prix=prix,
                                                source=source))


def _historique_prix(cx, sid, *cond):
    """Du plus ancien au plus récent : le dernier rencontré est le prix actuel."""
    return cx.execute(select(prix_fournisseurs, fournisseurs.c.nom.label('fournisseur'), articles.c.nom.label('article'),
                             articles.c.unite, articles.c.unite_achat)
                      .select_from(prix_fournisseurs.join(fournisseurs, fournisseurs.c.id == prix_fournisseurs.c.fournisseur_id)
                                   .join(articles, articles.c.id == prix_fournisseurs.c.article_id))
                      .where(prix_fournisseurs.c.societe_id == sid, fournisseurs.c.actif.is_(True), articles.c.actif.is_(True), *cond)
                      .order_by(prix_fournisseurs.c.id)).mappings().all()


def comparer_prix(cx, sid):
    """Par article : dernier prix de chaque fournisseur, du moins cher au plus cher."""
    par = {}
    for r in _historique_prix(cx, sid):
        x = par.setdefault(r['article_id'], {'article': r['article'], 'article_id': r['article_id'],
                                             'unite': r['unite_achat'] or r['unite'], 'offres': {}})
        avant = x['offres'].get(r['fournisseur_id'])
        x['offres'][r['fournisseur_id']] = {'fournisseur': r['fournisseur'], 'fournisseur_id': r['fournisseur_id'], 'prix': r['prix'],
                                            'date': r['date'], 'avant': avant['prix'] if avant and avant['prix'] != r['prix']
                                            else avant['avant'] if avant else None}
    for x in par.values():
        x['offres'] = sorted(x['offres'].values(), key=lambda o: o['prix'])
    return sorted(par.values(), key=lambda x: x['article'].lower())


def fournisseur(cx, sid, fid):
    f = _un(cx, fournisseurs, sid, fid, 'Fournisseur introuvable.')
    f['prix'] = [dict(r) for r in reversed(_historique_prix(cx, sid, prix_fournisseurs.c.fournisseur_id == f['id']))][:60]
    f['achats'] = liste_achats(cx, sid, fournisseur_id=f['id'])
    f['du'] = sum(a['recu_ttc'] - a['paye'] for a in f['achats'])
    return f


# ---------------------------------------------------------------- achats
def _montants(lgs, tva, cle='quantite'):
    ht = sum(arrondi(l[cle] * l['prix']) for l in lgs)
    return ht, arrondi(ht * (tva or 0))


def commander(cx, sid, uid, fid, brutes, tva=0, date_prevue=None, lieu_id=None, note='', valide=True):
    """Bon de commande fournisseur. brutes : [(article_id, quantité, prix)] en unités d'achat.
    Passé par un employé, il attend l'accord du gérant (valide=False)."""
    _un(cx, fournisseurs, sid, fid, 'Choisissez le fournisseur.')
    lgs = []
    for aid, q, prix in brutes:
        aid, q, prix = entier(aid), _nombre(q), entier(prix)
        if not aid or q == 0:
            continue
        if q < 0 or prix < 0:
            raise ErreurMetier('Quantités et prix doivent être positifs.')
        a = _stockable(cx, sid, aid)
        lgs.append({'societe_id': sid, 'article_id': aid, 'quantite': q, 'prix': prix, 'unite': a['unite_achat'] or a['unite'],
                    'coef': (a['coef_achat'] or 1) if a['unite_achat'] else 1})
    if not lgs:
        raise ErreurMetier('Ajoutez au moins un article avec sa quantité.')
    tva = min(max(_nombre(tva), 0), 1)
    aid = cx.execute(insert(achats).values(
        societe_id=sid, date=date.today(), date_prevue=date_prevue, fournisseur_id=fid, statut='commande' if valide else 'a_valider',
        lieu_id=lieu_secondaire(cx, sid, lieu_id), tva=tva, total_ttc=sum(_montants(lgs, tva)), note=(note or '').strip()[:1000],
        cree_par=uid)).inserted_primary_key[0]
    num = _numeroter(cx, achats, sid, aid, 'BCF', date.today())
    cx.execute(insert(achat_lignes), [{**l, 'achat_id': aid} for l in lgs])
    dernier = {r['article_id']: r['prix'] for r in _historique_prix(cx, sid, prix_fournisseurs.c.fournisseur_id == fid)}
    for l in lgs:
        if l['prix'] and dernier.get(l['article_id']) != l['prix']:
            noter_prix(cx, sid, fid, l['article_id'], l['prix'], num)
    tracer(cx, sid, uid, 'achat_commande', num)
    return aid, num


def achat(cx, sid, aid):
    a = _un(cx, achats, sid, aid, 'Commande fournisseur introuvable.')
    a['fournisseur'] = _un(cx, fournisseurs, sid, a['fournisseur_id'], 'Fournisseur introuvable.')
    a['par'] = cx.execute(select(utilisateurs.c.nom).where(utilisateurs.c.id == a['cree_par'])).scalar() or ''
    a['lignes'] = [dict(r) for r in cx.execute(
        select(achat_lignes, articles.c.nom, articles.c.reference, articles.c.nature, articles.c.unite.label('unite_stock'))
        .join(articles, articles.c.id == achat_lignes.c.article_id).where(achat_lignes.c.achat_id == a['id'])
        .order_by(achat_lignes.c.id)).mappings()]
    a['reste'] = a['recu_ttc'] - a['paye']
    return a


def liste_achats(cx, sid, statuts=None, fournisseur_id=None, n=200):
    q = (select(achats, fournisseurs.c.nom.label('fournisseur')).join(fournisseurs, fournisseurs.c.id == achats.c.fournisseur_id)
         .where(achats.c.societe_id == sid).order_by(achats.c.id.desc()).limit(n))
    if statuts:
        q = q.where(achats.c.statut.in_(statuts))
    if fournisseur_id:
        q = q.where(achats.c.fournisseur_id == fournisseur_id)
    return [dict(r) for r in cx.execute(q).mappings()]


def liste_receptions(cx, sid, achat_id):
    out = []
    for r in cx.execute(select(receptions, utilisateurs.c.nom.label('par'))
                        .select_from(receptions.outerjoin(utilisateurs, utilisateurs.c.id == receptions.c.utilisateur_id))
                        .where(receptions.c.societe_id == sid, receptions.c.achat_id == achat_id).order_by(receptions.c.id)).mappings():
        lgs = cx.execute(select(reception_lignes, achat_lignes.c.unite, articles.c.nom)
                         .select_from(reception_lignes.join(achat_lignes, achat_lignes.c.id == reception_lignes.c.achat_ligne_id)
                                      .join(articles, articles.c.id == achat_lignes.c.article_id))
                         .where(reception_lignes.c.reception_id == r['id']).order_by(reception_lignes.c.id)).mappings().all()
        out.append({**r, 'lignes': [dict(l) for l in lgs]})
    return out


def _changer(cx, t, id_, de, vers):
    """Passage d'état conditionnel : un double envoi ou deux personnes en même temps ne l'exécutent qu'une fois."""
    if cx.execute(update(t).where(t.c.id == id_, t.c.statut.in_(de)).values(statut=vers)).rowcount != 1:
        raise ErreurMetier('Cette opération a déjà été faite : rechargez la page.')


def valider_achat(cx, sid, uid, aid):
    a = _un(cx, achats, sid, aid, 'Commande fournisseur introuvable.')
    _changer(cx, achats, a['id'], ('a_valider',), 'commande')
    tracer(cx, sid, uid, 'achat_valide', a['numero'])


def arreter_achat(cx, sid, uid, aid):
    """Annule une commande dont rien n'est arrivé, ou clôt une commande reçue en partie."""
    a = _un(cx, achats, sid, aid, 'Commande fournisseur introuvable.')
    if a['statut'] == 'partielle':
        _changer(cx, achats, a['id'], ('partielle',), 'close')
    else:
        _changer(cx, achats, a['id'], ('a_valider', 'commande'), 'annulee')
    tracer(cx, sid, uid, 'achat_arrete', a['numero'])


def peut_receptionner(cx, soc, uid, a):
    """Séparation des tâches : celui qui a commandé ne contrôle pas la livraison, sauf s'il est seul dans l'espace
    ou si le gérant a désactivé la règle. Comme seul le gérant paie, personne ne peut commander, recevoir et payer le même achat."""
    return a['cree_par'] != uid or not taches_separees(cx, soc, uid)


def taches_separees(cx, soc, uid):
    """Règle active par défaut, réglable par le gérant dans Ma société ; sans effet tant qu'il n'y a pas d'équipe."""
    return bool(soc['atelier'] and soc['reception_separee']) and en_equipe(cx, soc['id'], uid)


def en_equipe(cx, sid, uid):
    return bool(cx.execute(select(utilisateurs.c.id).where(utilisateurs.c.societe_id == sid, utilisateurs.c.actif.is_(True),
                                                           utilisateurs.c.id != uid)).first())


def exiger_commande(cx, soc, uid):
    """Quand la règle s'applique, un achat ne se paie pas hors commande : la séparation des tâches serait contournée."""
    if taches_separees(cx, soc, uid):
        raise ErreurMetier('Un achat de marchandises ou de matières se paie depuis sa commande, dans Achats : '
                           'une personne commande, une autre contrôle la livraison, puis le gérant paie.')


def receptionner(cx, soc, uid, aid, saisies, version, note=''):
    """saisies : {ligne_id: (quantité acceptée, quantité refusée)} en unités d'achat.
    Entre en stock ce qui est accepté, au prix de la commande. Retourne (numéro, liste d'écarts en clair)."""
    sid, a = soc['id'], achat(cx, soc['id'], aid)
    if a['statut'] not in ACHAT_OUVERT:
        raise ErreurMetier('Cette commande n’attend pas de livraison.')
    if not peut_receptionner(cx, soc, uid, a):
        raise ErreurMetier('Vous avez passé cette commande : un autre membre de l’équipe doit contrôler la livraison.')
    if cx.execute(update(achats).where(achats.c.id == a['id'], achats.c.nb_receptions == entier(version))
                  .values(nb_receptions=achats.c.nb_receptions + 1)).rowcount != 1:
        raise ErreurMetier('Une réception vient déjà d’être enregistrée : vérifiez avant de recommencer.')
    lgs = []
    for l in a['lignes']:
        ok, ko = (_nombre(x) for x in saisies.get(l['id'], (0, 0)))
        if ok < 0 or ko < 0:
            raise ErreurMetier('Une quantité ne peut pas être négative.')
        lgs.append((l, ok, ko, max(l['quantite'] - l['recu'], 0)))
    if not any(ok or ko for _, ok, ko, _ in lgs):
        raise ErreurMetier('Indiquez les quantités reçues.')
    rid = cx.execute(insert(receptions).values(societe_id=sid, date=date.today(), achat_id=a['id'], note=(note or '').strip()[:500],
                                               utilisateur_id=uid)).inserted_primary_key[0]
    num, ecarts = _numeroter(cx, receptions, sid, rid, 'BR', date.today()), []
    for l, ok, ko, attendu in lgs:
        if not (ok or ko or attendu):
            continue
        cx.execute(insert(reception_lignes).values(societe_id=sid, reception_id=rid, achat_ligne_id=l['id'], attendu=attendu,
                                                   recu=ok, refuse=ko))
        if ok:
            art = article(cx, sid, l['article_id'])
            metier._entrer(cx, sid, uid, art, ok * l['coef'], l['prix'] / l['coef'], f'{num} · {a["fournisseur"]["nom"]}',
                           lieu_id=a['lieu_id'])
        cx.execute(update(achat_lignes).where(achat_lignes.c.id == l['id']).values(recu=achat_lignes.c.recu + ok,
                                                                                  refuse=achat_lignes.c.refuse + ko))
        l['recu'] += ok
        if abs(ok - attendu) > 1e-6:
            ecarts.append(f'{l["nom"]} : {ok:g} reçu{"s" if ok > 1 else ""} sur {attendu:g}' + (f', {ko:g} refusé{"s" if ko > 1 else ""}' if ko else ''))
        elif ko:
            ecarts.append(f'{l["nom"]} : {ko:g} refusé{"s" if ko > 1 else ""}')
    ht, tva = _montants(a['lignes'], a['tva'], 'recu')
    complet = all(l['recu'] >= l['quantite'] - 1e-6 for l in a['lignes'])
    cx.execute(update(achats).where(achats.c.id == a['id']).values(statut='recue' if complet else 'partielle', recu_ttc=ht + tva, recu_tva=tva))
    tracer(cx, sid, uid, 'reception', f'{num} sur {a["numero"]}' + (' · ' + ' ; '.join(ecarts) if ecarts else ''))
    return num, [e.replace('.', ',') for e in ecarts]


def payer_achat(cx, sid, uid, aid, montant, mode, justificatif=None):
    """Règle le fournisseur, au plus ce qui a été reçu et accepté. La dépense est répartie entre matières et marchandises."""
    a = achat(cx, sid, aid)
    montant = entier(montant)
    if a['reste'] <= 0:
        raise ErreurMetier('Rien à payer : le paiement se fait après la réception.')
    if montant <= 0 or montant > a['reste']:
        raise ErreurMetier(f'Montant à payer entre 1 et {a["reste"]}.')
    parts = {}
    for l in a['lignes']:
        r = metier.rubrique_achat(l)
        parts[r] = parts.get(r, 0) + l['recu'] * l['prix']
    parts = sorted((r, v) for r, v in parts.items() if v > 0)
    total, reste = sum(v for _, v in parts), montant
    for i, (r, v) in enumerate(parts):
        m = reste if i == len(parts) - 1 else min(arrondi(montant * v / total), reste)
        reste -= m
        if m:
            metier.mouvement(cx, sid, uid, 'depense', mode, r, f'Achat {a["numero"]} · {a["fournisseur"]["nom"]}', m,
                             tva=arrondi(m * a['recu_tva'] / a['recu_ttc']), tiers=a['fournisseur']['nom'], justificatif=justificatif,
                             achat_id=a['id'])
    cx.execute(update(achats).where(achats.c.id == a['id']).values(paye=achats.c.paye + montant))
    return a


# ---------------------------------------------------------------- réapprovisionnement
def reapprovisionner(cx, sid):
    """Ce qu'il faut commander, groupé par fournisseur le moins cher. Tient compte des commandes en route et des matières
    nécessaires aux fabrications prévues ; le stock chez les partenaires ou défectueux n'est pas disponible."""
    en_route = dict(cx.execute(
        select(achat_lignes.c.article_id, func.sum((achat_lignes.c.quantite - achat_lignes.c.recu) * achat_lignes.c.coef))
        .join(achats, achats.c.id == achat_lignes.c.achat_id)
        .where(achats.c.societe_id == sid, achats.c.statut.in_(('a_valider', *ACHAT_OUVERT)), achat_lignes.c.recu < achat_lignes.c.quantite)
        .group_by(achat_lignes.c.article_id)).all())
    besoins = dict(cx.execute(
        select(ordre_lignes.c.article_id, func.sum(ordre_lignes.c.prevu)).join(ordres, ordres.c.id == ordre_lignes.c.ordre_id)
        .where(ordres.c.societe_id == sid, ordres.c.statut == 'prevu').group_by(ordre_lignes.c.article_id)).all())
    bloque = dict(cx.execute(
        select(stock_lieux.c.article_id, func.sum(stock_lieux.c.quantite)).join(lieux, lieux.c.id == stock_lieux.c.lieu_id)
        .where(stock_lieux.c.societe_id == sid, lieux.c.type.in_(('depot', 'defectueux'))).group_by(stock_lieux.c.article_id)).all())
    offres = {x['article_id']: x['offres'] for x in comparer_prix(cx, sid)}
    groupes = {}
    for a in cx.execute(select(articles).where(articles.c.societe_id == sid, articles.c.actif.is_(True), articles.c.type == 'produit',
                                               articles.c.est_modele.is_not(True), articles.c.nature != 'fini')
                        .order_by(articles.c.nom)).mappings():
        dispo = a['stock'] - (bloque.get(a['id']) or 0)
        prevu = dispo + (en_route.get(a['id']) or 0) - (besoins.get(a['id']) or 0)
        mini, maxi = a['seuil_alerte'] or 0, max(a['seuil_max'] or 0, a['seuil_alerte'] or 0)
        # avec un mini on recommande dès qu'il est atteint ; sans mini, seulement s'il manque pour les fabrications prévues
        if prevu > mini + 1e-6 or (not mini and prevu >= -1e-6):
            continue
        manque = max(maxi - prevu, 0)
        coef = (a['coef_achat'] or 1) if a['unite_achat'] else 1
        q = math.ceil(manque / coef - 1e-6) if a['unite_achat'] or manque == int(manque) else round(manque, 2)
        if q <= 0:
            q = 1
        o = (offres.get(a['id']) or [None])[0]
        g = groupes.setdefault(o['fournisseur_id'] if o else 0, {'fournisseur_id': o['fournisseur_id'] if o else 0,
                                                                'fournisseur': o['fournisseur'] if o else '', 'lignes': [], 'total': 0})
        prix = o['prix'] if o else arrondi((a['prix_achat'] or 0) * coef)
        g['lignes'].append({**a, 'dispo': dispo, 'en_route': en_route.get(a['id']) or 0, 'besoins': besoins.get(a['id']) or 0,
                            'q': q, 'unite_cmd': a['unite_achat'] or a['unite'], 'prix_cmd': prix})
        g['total'] += arrondi(q * prix)
    return sorted(groupes.values(), key=lambda g: (not g['fournisseur_id'], g['fournisseur'].lower()))


# ---------------------------------------------------------------- fiches techniques
def _cout_matiere(a):
    """Coût actuel d'une unité de stock : coût moyen s'il y en a un, sinon dernier prix d'achat."""
    return a['cump'] or a['prix_achat'] or 0


def fiche(cx, sid, art, cout_horaire=0):
    """Fiche technique d'un article ; une variante sans fiche utilise celle de son modèle. Coûts calculés aux prix du jour."""
    f = None
    for aid in (art['id'], art['modele_id']):
        f = f or (cx.execute(select(fiches).where(fiches.c.societe_id == sid, fiches.c.article_id == aid)).mappings().first() if aid else None)
    if not f:
        return None
    f = dict(f)
    f['lignes'] = []
    for r in cx.execute(select(fiche_lignes.c.quantite.label('q'), articles).join(articles, articles.c.id == fiche_lignes.c.article_id)
                        .where(fiche_lignes.c.fiche_id == f['id']).order_by(fiche_lignes.c.id)).mappings():
        f['lignes'].append({**r, 'cout_u': _cout_matiere(r), 'cout': r['q'] * _cout_matiere(r)})
    f['matieres'] = round(sum(l['cout'] for l in f['lignes']))
    f['mo'] = f['main_oeuvre'] or round((f['minutes'] or 0) * (cout_horaire or 0) / 60)
    f['cout'] = f['matieres'] + f['mo'] + (f['autres'] or 0)
    f['marge'] = prix_courant(art) - f['cout']
    f['taux'] = f['marge'] / prix_courant(art) if prix_courant(art) else None
    f['heritee'] = f['article_id'] != art['id']
    f['incomplete'] = any(not l['cout_u'] for l in f['lignes'])
    return f


def enregistrer_fiche(cx, sid, uid, art_id, brutes, minutes=0, main_oeuvre=0, autres=0, note=''):
    a = article(cx, sid, art_id)
    if a['type'] != 'produit' or a['nature'] in ('matiere', 'emballage'):
        raise ErreurMetier('Une fiche technique se fait sur un produit que vous fabriquez.')
    qs = _quantites(brutes, 'Ajoutez au moins une matière.')
    for aid, _ in qs:
        if aid == a['id'] or _stockable(cx, sid, aid)['modele_id'] == a['id']:
            raise ErreurMetier('Un produit ne peut pas entrer dans sa propre fabrication.')
    vals = dict(minutes=max(entier(minutes), 0), main_oeuvre=max(entier(main_oeuvre), 0), autres=max(entier(autres), 0),
                note=(note or '').strip()[:1000])
    fid = cx.execute(select(fiches.c.id).where(fiches.c.societe_id == sid, fiches.c.article_id == art_id)).scalar()
    if fid:
        cx.execute(update(fiches).where(fiches.c.id == fid).values(**vals))
        cx.execute(fiche_lignes.delete().where(fiche_lignes.c.fiche_id == fid))
    else:
        fid = cx.execute(insert(fiches).values(societe_id=sid, article_id=art_id, **vals)).inserted_primary_key[0]
    cx.execute(insert(fiche_lignes), [{'societe_id': sid, 'fiche_id': fid, 'article_id': aid, 'quantite': q} for aid, q in qs])
    cx.execute(update(articles).where(articles.c.societe_id == sid, (articles.c.id == art_id) | (articles.c.modele_id == art_id))
               .values(nature='fini'))
    tracer(cx, sid, uid, 'fiche_technique', a['nom'])


def liste_modeles(cx, sid, cout_horaire=0):
    """Produits fabriqués (hors variantes, sauf si elles ont leur propre fiche), avec coût de revient et marge."""
    propres = set(cx.execute(select(fiches.c.article_id).where(fiches.c.societe_id == sid)).scalars())
    return [{**a, 'fiche': fiche(cx, sid, dict(a), cout_horaire)} for a in cx.execute(
        select(articles).where(articles.c.societe_id == sid, articles.c.actif.is_(True), articles.c.type == 'produit',
                               articles.c.nature.in_(metier.NATURES_VENTE)).order_by(articles.c.nom)).mappings()
        if a['id'] in propres or (not a['modele_id'] and a['nature'] == 'fini')]


# ---------------------------------------------------------------- variantes
def creer_variantes(cx, sid, uid, art_id, tailles, couleurs):
    """Crée une variante vendable par taille et couleur. L'article d'origine devient le modèle et ne se vend plus lui-même."""
    m = article(cx, sid, art_id)
    if m['type'] != 'produit' or m['modele_id'] or m['nature'] not in metier.NATURES_VENTE:
        raise ErreurMetier('Les variantes se créent sur un produit vendu, qui n’est pas déjà une variante.')
    if abs(m['stock']) > 1e-6:
        raise ErreurMetier(f'« {m["nom"]} » a encore {m["stock"]:g} en stock. Mettez son stock à zéro par un inventaire, '
                           'créez les variantes, puis entrez le stock de chacune.')
    def choix(texte, n):
        vus = []
        for x in (texte or '').replace(';', ',').split(','):
            x = x.strip()[:n]
            if x and x.lower() not in [v.lower() for v in vus]:
                vus.append(x)
        return vus or ['']
    ts, cs = choix(tailles, 30), choix(couleurs, 40)
    if ts == cs == ['']:
        raise ErreurMetier('Indiquez au moins une taille ou une couleur.')
    if len(ts) * len(cs) > 60:
        raise ErreurMetier('60 variantes au maximum à la fois.')
    deja = {((t or '').lower(), (c or '').lower()) for t, c in cx.execute(select(articles.c.taille, articles.c.couleur).where(
        articles.c.societe_id == sid, articles.c.modele_id == art_id, articles.c.actif.is_(True)))}
    n = 0
    for t in ts:
        for c in cs:
            if (t.lower(), c.lower()) in deja:
                continue
            suffixe = ' · '.join(x for x in (t, c) if x)
            cx.execute(insert(articles).values(
                societe_id=sid, nom=f'{m["nom"][:120]} · {suffixe}', type='produit', modele_id=art_id, taille=t, couleur=c,
                reference='-'.join(x for x in (m['reference'][:30], t[:8].upper(), c[:8].upper()) if x) if m['reference'] else '',
                **{k: m[k] for k in ('unite', 'collection', 'prix_vente', 'prix_achat', 'tva', 'nature', 'seuil_alerte', 'seuil_max',
                                     'unite_achat', 'coef_achat', 'prix_solde', 'solde_fin')}))
            n += 1
    if not n:
        raise ErreurMetier('Ces variantes existent déjà.')
    cx.execute(update(articles).where(articles.c.id == art_id).values(est_modele=True))
    tracer(cx, sid, uid, 'variantes', f'{m["nom"]} : {n}')
    return n


# ---------------------------------------------------------------- ordres de fabrication
def enregistrer_artisan(cx, sid, uid, f, aid=None):
    vals = dict(nom=(f.get('nom') or '').strip()[:120], telephone=(f.get('telephone') or '').strip()[:60],
                metier=(f.get('metier') or '').strip()[:80])
    if not vals['nom']:
        raise ErreurMetier('Le nom est obligatoire.')
    if aid:
        _un(cx, artisans, sid, aid, 'Personne introuvable.')
        cx.execute(update(artisans).where(artisans.c.id == aid).values(**vals))
    else:
        cx.execute(insert(artisans).values(societe_id=sid, **vals))
    tracer(cx, sid, uid, 'artisan_enregistre', vals['nom'])


def retirer_artisan(cx, sid, uid, aid):
    x = _un(cx, artisans, sid, aid, 'Personne introuvable.')
    if cx.execute(select(ordres.c.id).where(ordres.c.artisan_id == x['id'], ordres.c.statut.in_(ORDRE_OUVERT))).first():
        raise ErreurMetier(f'{x["nom"]} a encore des fabrications en cours : confiez-les à quelqu’un d’autre d’abord.')
    cx.execute(update(artisans).where(artisans.c.id == x['id']).values(actif=False))
    tracer(cx, sid, uid, 'artisan_retire', x['nom'])


def charge_atelier(cx, sid, debut, fin):
    """Charge en cours et production du mois, par couturier ou artisan."""
    x = {a['id']: {**a, 'ordres': 0, 'pieces': 0, 'minutes': 0, 'retards': 0, 'fait': 0, 'rebuts': 0, 'du': 0} for a in cx.execute(
        select(artisans).where(artisans.c.societe_id == sid, artisans.c.actif.is_(True)).order_by(artisans.c.nom)).mappings()}
    for o in cx.execute(select(ordres).where(ordres.c.societe_id == sid, ordres.c.artisan_id.isnot(None))).mappings():
        p = x.get(o['artisan_id'])
        if not p:
            continue
        if o['statut'] in ORDRE_OUVERT:
            p['ordres'] += 1
            p['pieces'] += o['quantite']
            p['minutes'] += o['minutes'] or 0
            p['retards'] += bool(o['date_limite'] and o['date_limite'] < date.today())
        elif o['statut'] == 'termine' and debut <= o['termine_le'] <= fin:
            p['fait'] += o['produit']
            p['rebuts'] += o['rebuts']
            p['du'] += round((o['produit'] + o['rebuts']) * o['main_oeuvre'])
    return list(x.values())


def creer_ordre(cx, sid, uid, art_id, quantite, matieres, artisan_id=None, date_limite=None, document_id=None, lieu_id=None,
                lieu_entree_id=None, note='', cout_horaire=0):
    """matieres : [(article_id, quantité totale)], ou None pour reprendre la fiche technique."""
    a, q = _stockable(cx, sid, art_id), _nombre(quantite)
    if a['nature'] in ('matiere', 'emballage'):
        raise ErreurMetier('Choisissez un produit que vous fabriquez.')
    if q <= 0:
        raise ErreurMetier('Indiquez la quantité à fabriquer.')
    f = fiche(cx, sid, a, cout_horaire)
    if matieres is None:
        if not f:
            raise ErreurMetier(f'« {a["nom"]} » n’a pas de fiche technique : indiquez les matières à utiliser.')
        matieres = [(l['id'], round(l['q'] * q, 4)) for l in f['lignes']]
    qs = _quantites(matieres, 'Indiquez au moins une matière.')
    for mid, _ in qs:
        if mid == a['id']:
            raise ErreurMetier('Un produit ne peut pas entrer dans sa propre fabrication.')
        _stockable(cx, sid, mid)
    if artisan_id:
        _un(cx, artisans, sid, artisan_id, 'Couturier ou artisan introuvable.')
    if document_id:
        metier._commande(cx, sid, document_id)
    oid = cx.execute(insert(ordres).values(
        societe_id=sid, date=date.today(), date_limite=date_limite, article_id=a['id'], quantite=q, document_id=document_id or None,
        artisan_id=artisan_id or None, statut='prevu', lieu_id=lieu_secondaire(cx, sid, lieu_id),
        lieu_entree_id=lieu_secondaire(cx, sid, lieu_entree_id), minutes=round((f['minutes'] or 0) * q) if f else 0,
        main_oeuvre=f['mo'] if f else 0, autres=f['autres'] or 0 if f else 0, note=(note or '').strip()[:1000],
        cree_par=uid)).inserted_primary_key[0]
    num = _numeroter(cx, ordres, sid, oid, 'OF', date.today())
    cx.execute(insert(ordre_lignes), [{'societe_id': sid, 'ordre_id': oid, 'article_id': mid, 'prevu': mq} for mid, mq in qs])
    tracer(cx, sid, uid, 'fabrication_prevue', f'{num} {q:g} {a["nom"]}')
    return oid, num


def ordre(cx, sid, oid):
    o = _un(cx, ordres, sid, oid, 'Ordre de fabrication introuvable.')
    o['article'] = article(cx, sid, o['article_id'])
    o['artisan'] = cx.execute(select(artisans.c.nom).where(artisans.c.id == o['artisan_id'])).scalar() if o['artisan_id'] else ''
    o['commande'] = dict(cx.execute(select(documents.c.id, documents.c.numero, documents.c.client_nom, documents.c.note)
                                    .where(documents.c.id == o['document_id'], documents.c.societe_id == sid)).mappings().first() or {}) \
        if o['document_id'] else {}
    o['lignes'] = []
    for l in cx.execute(select(ordre_lignes.c.id.label('ligne_id'), ordre_lignes.c.prevu, ordre_lignes.c.utilise, ordre_lignes.c.chutes,
                               ordre_lignes.c.cout_unitaire, articles)
                        .join(articles, articles.c.id == ordre_lignes.c.article_id).where(ordre_lignes.c.ordre_id == o['id'])
                        .order_by(ordre_lignes.c.id)).mappings():
        o['lignes'].append({**l, 'dispo': quantite_lieu(cx, l, o['lieu_id'])})
    o['retard'] = bool(o['statut'] in ORDRE_OUVERT and o['date_limite'] and o['date_limite'] < date.today())
    return o


def liste_ordres(cx, sid, statuts=None, document_id=None, n=200):
    q = (select(ordres, articles.c.nom.label('article'), artisans.c.nom.label('artisan'), documents.c.client_nom)
         .select_from(ordres.join(articles, articles.c.id == ordres.c.article_id).outerjoin(artisans, artisans.c.id == ordres.c.artisan_id)
                      .outerjoin(documents, documents.c.id == ordres.c.document_id))
         .where(ordres.c.societe_id == sid).limit(n))
    q = q.order_by(ordres.c.date_limite.is_(None), ordres.c.date_limite, ordres.c.id) if statuts and set(statuts) <= set(ORDRE_OUVERT) \
        else q.order_by(ordres.c.id.desc())
    if statuts:
        q = q.where(ordres.c.statut.in_(statuts))
    if document_id:
        q = q.where(ordres.c.document_id == document_id)
    return [{**o, 'retard': bool(o['statut'] in ORDRE_OUVERT and o['date_limite'] and o['date_limite'] < date.today())}
            for o in cx.execute(q).mappings()]


def lancer_ordre(cx, sid, uid, oid):
    """Sort les matières du stock au coût du moment et met la commande client « en cours »."""
    o = ordre(cx, sid, oid)
    manques = [f'{l["nom"]} (il manque {unites(l["prevu"] - max(l["dispo"], 0), l["unite"])})'
               for l in o['lignes'] if l['dispo'] < l['prevu'] - 1e-6]
    if manques and o['statut'] == 'prevu':
        raise ErreurMetier('Matières insuffisantes : ' + ', '.join(manques) + '.')
    _changer(cx, ordres, o['id'], ('prevu',), 'en_cours')
    for l in o['lignes']:
        bouger(cx, sid, uid, article(cx, sid, l['id']), -l['prevu'], 'production', f'{o["numero"]} · {o["article"]["nom"]}', lieu_id=o['lieu_id'])
        cx.execute(update(ordre_lignes).where(ordre_lignes.c.id == l['ligne_id']).values(utilise=l['prevu'], cout_unitaire=l['cump']))
    if o['document_id']:
        cx.execute(update(documents).where(documents.c.id == o['document_id'], documents.c.societe_id == sid, documents.c.statut == 'recue')
                   .values(statut='en_cours'))
    tracer(cx, sid, uid, 'fabrication_lancee', o['numero'])


def terminer_ordre(cx, sid, uid, oid, produit, rebuts=0, reels=None):
    """reels : {ligne_id: (quantité réellement utilisée, dont chutes)}. Le surplus de matière revient en stock, le dépassement en sort.
    Les bonnes pièces entrent en stock au coût complet : matières, main-d'œuvre et autres frais, rebuts compris."""
    o, reels = ordre(cx, sid, oid), reels or {}
    produit, rebuts = _nombre(produit), _nombre(rebuts)
    if produit < 0 or rebuts < 0 or produit + rebuts <= 0:
        raise ErreurMetier('Indiquez combien de pièces ont été fabriquées.')
    _changer(cx, ordres, o['id'], ('en_cours',), 'termine')
    matieres = 0.0
    for l in o['lignes']:
        utilise, chutes = reels.get(l['ligne_id'], (l['utilise'], 0))
        utilise, chutes = _nombre(utilise, l['utilise']), _nombre(chutes)
        if utilise < 0 or chutes < 0 or chutes > utilise + 1e-6:
            raise ErreurMetier(f'« {l["nom"]} » : les chutes font partie de la quantité utilisée, elles ne peuvent pas la dépasser.')
        ecart = round(l['utilise'] - utilise, 6)
        if ecart:
            bouger(cx, sid, uid, article(cx, sid, l['id']), ecart, 'production',
                   f'{o["numero"]} · {"matière rendue" if ecart > 0 else "matière en plus"}', lieu_id=o['lieu_id'], cout=l['cout_unitaire'])
        cx.execute(update(ordre_lignes).where(ordre_lignes.c.id == l['ligne_id']).values(utilise=utilise, chutes=chutes))
        matieres += utilise * l['cout_unitaire']
    cout = round(matieres + (produit + rebuts) * ((o['main_oeuvre'] or 0) + (o['autres'] or 0)))
    if produit:
        metier._entrer(cx, sid, uid, article(cx, sid, o['article_id']), produit, cout / produit, o['numero'],
                       lieu_id=o['lieu_entree_id'], type_='fabrication')
    cx.execute(update(ordres).where(ordres.c.id == o['id']).values(produit=produit, rebuts=rebuts, cout_total=cout, termine_le=date.today()))
    tracer(cx, sid, uid, 'fabrication_terminee', f'{o["numero"]} {produit:g} bonnes, {rebuts:g} rebuts, coût {cout}')
    return o


def annuler_ordre(cx, sid, uid, oid):
    """Annule un ordre ; s'il était lancé, les matières sorties reviennent en stock."""
    o = ordre(cx, sid, oid)
    _changer(cx, ordres, o['id'], (o['statut'],) if o['statut'] in ORDRE_OUVERT else (), 'annule')
    if o['statut'] == 'en_cours':
        for l in o['lignes']:
            bouger(cx, sid, uid, article(cx, sid, l['id']), l['utilise'], 'production', f'{o["numero"]} annulé', lieu_id=o['lieu_id'],
                   cout=l['cout_unitaire'])
    tracer(cx, sid, uid, 'fabrication_annulee', o['numero'])


def confier_ordre(cx, sid, uid, oid, artisan_id, date_limite):
    o = _un(cx, ordres, sid, oid, 'Ordre de fabrication introuvable.')
    if o['statut'] not in ORDRE_OUVERT:
        raise ErreurMetier('Cette fabrication est terminée.')
    if artisan_id:
        _un(cx, artisans, sid, artisan_id, 'Couturier ou artisan introuvable.')
    cx.execute(update(ordres).where(ordres.c.id == o['id']).values(artisan_id=artisan_id or None, date_limite=date_limite))
    tracer(cx, sid, uid, 'fabrication_confiee', o['numero'])


# ---------------------------------------------------------------- ancienneté du stock et soldes
def anciennete(cx, sid):
    """Âge du stock vendable, en supposant que les plus anciennes entrées partent les premières."""
    entrees = {}
    for aid, d, q in cx.execute(select(stock_mvts.c.article_id, stock_mvts.c.date, stock_mvts.c.quantite).where(
            stock_mvts.c.societe_id == sid, stock_mvts.c.quantite > 0, stock_mvts.c.type.in_(('entree', 'fabrication', 'inventaire')))
            .order_by(stock_mvts.c.date.desc(), stock_mvts.c.id.desc())):
        entrees.setdefault(aid, []).append((d, q))
    defect = dict(cx.execute(select(stock_lieux.c.article_id, func.sum(stock_lieux.c.quantite)).join(lieux, lieux.c.id == stock_lieux.c.lieu_id)
                             .where(stock_lieux.c.societe_id == sid, lieux.c.type == 'defectueux').group_by(stock_lieux.c.article_id)).all())
    six, douze = date.today() - timedelta(days=183), date.today() - timedelta(days=365)
    out, tot = [], {'recent': 0, 'six': 0, 'douze': 0, 'defectueux': 0}
    for a in cx.execute(select(articles).where(articles.c.societe_id == sid, articles.c.type == 'produit', articles.c.stock > 0)
                        .order_by(articles.c.nom)).mappings():
        mauvais = max(defect.get(a['id']) or 0, 0)
        tot['defectueux'] += mauvais * a['cump']
        reste = bon = a['stock'] - mauvais
        if bon <= 1e-6:
            continue
        t, plus_vieux = {'recent': 0, 'six': 0, 'douze': 0}, None
        for d, q in entrees.get(a['id'], []):
            pris = min(q, reste)
            if pris <= 1e-6:
                break
            t['douze' if d <= douze else 'six' if d <= six else 'recent'] += pris
            plus_vieux, reste = d, reste - pris
        t['recent'] += max(reste, 0)    # entrée inconnue (retour client…) : comptée comme récente
        for k in t:
            tot[k] += t[k] * a['cump']
        if t['six'] or t['douze']:
            out.append({**a, **t, 'depuis': plus_vieux, 'jours': (date.today() - plus_vieux).days, 'valeur': round((t['six'] + t['douze']) * a['cump'])})
    return sorted(out, key=lambda x: -x['jours']), {k: round(v) for k, v in tot.items()}


def solder(cx, sid, uid, art_id, prix, fin=None):
    """Solde décidée par le gérant : prix HT appliqué partout jusqu'à la date de fin. Prix 0 = fin de la solde."""
    a, prix = article(cx, sid, art_id), entier(prix)
    if prix < 0 or prix >= a['prix_vente'] > 0 and prix:
        raise ErreurMetier(f'Le prix soldé doit être inférieur au prix normal ({a["prix_vente"]}).')
    if fin and fin < date.today():
        raise ErreurMetier('La date de fin est déjà passée.')
    cx.execute(update(articles).where(articles.c.societe_id == sid, (articles.c.id == art_id) | (articles.c.modele_id == art_id))
               .values(prix_solde=prix, solde_fin=fin if prix else None))
    tracer(cx, sid, uid, 'solde' if prix else 'solde_arretee', f'{a["nom"]} {prix or ""}')
    return a, prix


# ---------------------------------------------------------------- synthèses
def a_suivre(cx, sid):
    """Compteurs du menu et du tableau de bord."""
    def n(q):
        return cx.execute(q).scalar() or 0
    return {
        'achats_a_valider': n(select(func.count()).where(achats.c.societe_id == sid, achats.c.statut == 'a_valider')),
        'achats_retard': n(select(func.count()).where(achats.c.societe_id == sid, achats.c.statut.in_(ACHAT_OUVERT),
                                                      achats.c.date_prevue < date.today())),
        'ordres_retard': n(select(func.count()).where(ordres.c.societe_id == sid, ordres.c.statut.in_(ORDRE_OUVERT),
                                                      ordres.c.date_limite < date.today())),
        'ordres_ouverts': n(select(func.count()).where(ordres.c.societe_id == sid, ordres.c.statut.in_(ORDRE_OUVERT)))}


def synthese(cx, sid):
    s = a_suivre(cx, sid)
    s['du_fournisseurs'] = int(cx.execute(select(func.coalesce(func.sum(achats.c.recu_ttc - achats.c.paye), 0))
                                          .where(achats.c.societe_id == sid)).scalar())
    return s


def controles(cx, sid, debut, fin):
    """À relire chaque mois : écarts de réception, livraisons contrôlées par l'acheteur, pertes et rebuts."""
    ecarts = []
    for r in cx.execute(select(receptions.c.numero, receptions.c.date, receptions.c.utilisateur_id, achats.c.id, achats.c.cree_par,
                               achats.c.numero.label('achat'), articles.c.nom, reception_lignes.c.attendu, reception_lignes.c.recu,
                               reception_lignes.c.refuse, utilisateurs.c.nom.label('par'))
                        .select_from(receptions.join(achats, achats.c.id == receptions.c.achat_id)
                                     .join(reception_lignes, reception_lignes.c.reception_id == receptions.c.id)
                                     .join(achat_lignes, achat_lignes.c.id == reception_lignes.c.achat_ligne_id)
                                     .join(articles, articles.c.id == achat_lignes.c.article_id)
                                     .outerjoin(utilisateurs, utilisateurs.c.id == receptions.c.utilisateur_id))
                        .where(receptions.c.societe_id == sid, receptions.c.date.between(debut, fin)).order_by(receptions.c.id.desc())).mappings():
        meme = r['utilisateur_id'] == r['cree_par']
        if abs(r['recu'] - r['attendu']) > 1e-6 or r['refuse'] or meme:
            ecarts.append({**r, 'meme': meme})
    pertes = [{'date': r['date'], 'libelle': f'{-r["quantite"]:g} × {r["nom"]}'.replace('.', ','), 'detail': r['libelle'],
               'valeur': round(-r['quantite'] * (r['cout_unitaire'] or 0))} for r in cx.execute(
        select(stock_mvts, articles.c.nom).join(articles, articles.c.id == stock_mvts.c.article_id)
        .where(stock_mvts.c.societe_id == sid, stock_mvts.c.type == 'perte', stock_mvts.c.date.between(debut, fin))).mappings()]
    for o in cx.execute(select(ordres, articles.c.nom.label('article')).join(articles, articles.c.id == ordres.c.article_id)
                        .where(ordres.c.societe_id == sid, ordres.c.statut == 'termine', ordres.c.termine_le.between(debut, fin))).mappings():
        chutes = sum((c or 0) * (cu or 0) for c, cu in cx.execute(
            select(ordre_lignes.c.chutes, ordre_lignes.c.cout_unitaire).where(ordre_lignes.c.ordre_id == o['id'])))
        if o['rebuts']:
            pertes.append({'date': o['termine_le'], 'libelle': f'{o["rebuts"]:g} rebut(s) de {o["article"]}'.replace('.', ','), 'detail': o['numero'],
                           'valeur': round(o['cout_total'] * o['rebuts'] / (o['produit'] + o['rebuts']))})
        if chutes:
            pertes.append({'date': o['termine_le'], 'libelle': f'Chutes de matières · {o["article"]}', 'detail': o['numero'], 'valeur': round(chutes)})
    return {'receptions': ecarts, 'pertes': sorted(pertes, key=lambda p: p['date'], reverse=True), 'total_pertes': sum(p['valeur'] for p in pertes)}


def a_fabriquer(cx, sid):
    """Produits finis passés sous leur minimum, fabrications en cours déduites."""
    en_cours = dict(cx.execute(select(ordres.c.article_id, func.sum(ordres.c.quantite)).where(
        ordres.c.societe_id == sid, ordres.c.statut.in_(ORDRE_OUVERT), ordres.c.document_id.is_(None)).group_by(ordres.c.article_id)).all())
    out = []
    for a in cx.execute(select(articles).where(articles.c.societe_id == sid, articles.c.nature == 'fini', metier.EN_ALERTE,
                                               articles.c.seuil_alerte > 0).order_by(articles.c.nom)).mappings():
        prevu = a['stock'] + (en_cours.get(a['id']) or 0)
        q = max(math.ceil(max(a['seuil_max'] or 0, a['seuil_alerte']) - prevu - 1e-6), 1)
        if prevu <= a['seuil_alerte']:
            out.append({**a, 'en_cours': en_cours.get(a['id']) or 0, 'q': q})
    return out
