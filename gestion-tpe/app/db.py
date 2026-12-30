"""Base de données du kit de gestion.

En production : PostgreSQL (Supabase, Neon…) via la variable DATABASE_URL.
En local et dans les tests : SQLite (fichier gestion.db par défaut).
Toutes les tables métier portent societe_id : chaque requête filtre sur la société connectée.
Les montants sont des entiers (FCFA, GNF, KMF et CDF se gèrent sans centimes).
"""
import os

from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, MetaData, String, Table,
                        Text, UniqueConstraint, create_engine, func)

meta = MetaData()


def _url():
    url = os.environ.get('DATABASE_URL', 'sqlite:///gestion.db')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    if url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url


def _id():
    return Column('id', Integer, primary_key=True)


def _soc():
    return Column('societe_id', Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)


societes = Table('societes', meta, _id(),
                 Column('licence', String(120), nullable=False, unique=True),
                 Column('raison_sociale', String(200), nullable=False),
                 Column('pays', String(2), nullable=False),
                 Column('devise', String(10), nullable=False),
                 Column('forme', String(40), default=''),
                 Column('adresse', String(300), default=''),
                 Column('telephone', String(60), default=''),
                 Column('email', String(160), default=''),
                 Column('rccm', String(80), default=''),
                 Column('niu', String(80), default=''),
                 Column('regime', String(80), default=''),
                 Column('assujetti_tva', Boolean, default=True),
                 Column('mentions', Text, default=''),
                 Column('logo', Text, default=''),           # data URI (PNG/JPEG), 300 Ko max
                 Column('couleur1', String(7), default='#331C77'),
                 Column('couleur2', String(7), default='#FF2FED'),
                 # règles de contrôle (0 = désactivé)
                 Column('remise_max_employe', Float, default=0),       # % ; au-delà, validation du gérant
                 Column('seuil_justificatif', Integer, default=0),     # photo du reçu exigée à partir de ce montant
                 Column('seuil_validation', Integer, default=0),       # dépense d'un employé validée par le gérant à partir de ce montant
                 # option « Atelier » : achats, fabrication, lieux de stock, dépôt-vente
                 Column('atelier', Boolean, default=False),
                 Column('reception_separee', Boolean, default=True),   # règle des achats, réglable dans Ma société (atelier.taches_separees)
                 Column('cout_horaire', Integer, default=0),           # main-d'œuvre, quand un modèle n'a pas de prix à la pièce
                 # offre achetée : nombre d'employés (voir licences.py). Un changement peut être prévu à l'échéance.
                 Column('offre', String(20), default='standard'),
                 Column('offre_suivante', String(20), default=''),
                 Column('offre_suivante_le', Date),
                 Column('cree_le', DateTime, server_default=func.now()),
                 Column('expire_le', Date, nullable=False))

utilisateurs = Table('utilisateurs', meta, _id(), _soc(),
                     Column('nom', String(120), nullable=False),
                     Column('identifiant', String(160), nullable=False, unique=True),
                     Column('secret', String(300), nullable=False),  # mot de passe (gérant) ou PIN (employé), haché
                     Column('role', String(10), nullable=False),     # gerant | employe
                     Column('fonction', String(14), default=''),     # voir droits.FONCTIONS ; vide = employé polyvalent
                     Column('actif', Boolean, default=True),
                     Column('echecs', Integer, default=0),
                     Column('bloque_jusqua', DateTime))

clients = Table('clients', meta, _id(), _soc(),
                Column('nom', String(200), nullable=False),
                Column('telephone', String(60), default=''),
                Column('email', String(160), default=''),
                Column('adresse', String(300), default=''),
                Column('niu', String(80), default=''),
                Column('actif', Boolean, default=True))

articles = Table('articles', meta, _id(), _soc(),
                 Column('reference', String(60), default=''),
                 Column('nom', String(200), nullable=False),
                 Column('type', String(10), nullable=False, default='produit'),  # produit | service
                 Column('unite', String(30), default='unité'),
                 Column('prix_vente', Integer, nullable=False, default=0),      # HT
                 Column('prix_achat', Integer, nullable=False, default=0),      # HT, prix d'achat de référence
                 Column('tva', Float, nullable=False, default=0.18),
                 Column('stock', Float, nullable=False, default=0),
                 Column('cump', Float, nullable=False, default=0),             # coût unitaire moyen pondéré
                 Column('seuil_alerte', Float, nullable=False, default=0),
                 Column('seuil_max', Float, default=0),                        # stock visé lors d'un réapprovisionnement
                 Column('nature', String(12), default='marchandise'),          # voir metier.NATURES
                 Column('unite_achat', String(30), default=''),                # rouleau, carton… vide = unité de stock
                 Column('coef_achat', Float, default=1),                       # unités de stock dans une unité d'achat
                 Column('code', String(40), default=''),                       # code-barres ou QR ; vide = code du kit
                 Column('modele_id', Integer),                                 # variante : article « modèle » d'origine
                 Column('est_modele', Boolean, default=False),                 # a des variantes : ne se vend pas lui-même
                 Column('taille', String(30), default=''),
                 Column('couleur', String(40), default=''),
                 Column('collection', String(60), default=''),                 # saison ou ligne de produits
                 Column('prix_solde', Integer, default=0),                     # HT ; 0 = pas de solde
                 Column('solde_fin', Date),
                 Column('actif', Boolean, default=True))

documents = Table('documents', meta, _id(), _soc(),
                  Column('type', String(10), nullable=False),     # devis | commande | facture | avoir
                  Column('numero', String(40)),                   # attribué à la validation (factures) ou création (devis)
                  Column('date', Date, nullable=False),
                  Column('echeance', Date),
                  Column('client_id', Integer, ForeignKey('clients.id')),
                  Column('client_nom', String(200), default=''),
                  Column('statut', String(12), nullable=False),   # brouillon | valide | accepte | refuse | converti | annule ; commande : recue | en_cours | prete | livree | annulee
                  Column('total_ht', Integer, default=0),
                  Column('total_tva', Integer, default=0),
                  Column('total_ttc', Integer, default=0),
                  Column('paye', Integer, default=0),
                  Column('avoir_ttc', Integer, default=0),        # retours partiels déduits de la facture
                  Column('origine_id', Integer),                  # devis d'origine, ou facture corrigée par un avoir
                  Column('note', Text, default=''),
                  Column('comptoir', Boolean, default=False),
                  Column('canal', String(20), default='boutique'),
                  Column('livreur', String(120), default=''),
                  Column('lieu_id', Integer),                     # lieu d'où sort le stock ; vide = lieu principal
                  Column('commission', Integer, default=0),       # dépôt-vente : part TTC gardée par le partenaire
                  Column('cree_par', Integer),
                  Column('cree_le', DateTime, server_default=func.now()),
                  UniqueConstraint('societe_id', 'type', 'numero', name='uq_numero'))

lignes = Table('lignes', meta, _id(),
               Column('document_id', Integer, ForeignKey('documents.id', ondelete='CASCADE'), nullable=False, index=True),
               Column('article_id', Integer, ForeignKey('articles.id')),
               Column('designation', String(300), nullable=False),
               Column('quantite', Float, nullable=False),
               Column('prix', Integer, nullable=False),        # HT unitaire
               Column('remise', Float, default=0),             # en %
               Column('tva', Float, nullable=False),
               Column('ordre', Integer, default=0),
               Column('nature', String(12), default=''),       # '' | livraison
               Column('ligne_origine_id', Integer))            # avoir partiel : ligne de facture retournée

# Livre de recettes et de dépenses (= mouvements de trésorerie, système minimal de trésorerie)
tresorerie = Table('tresorerie', meta, _id(), _soc(),
                   Column('numero', Integer, nullable=False),     # n° de pièce chronologique par société
                   Column('date', Date, nullable=False),
                   Column('sens', String(8), nullable=False),     # recette | depense
                   Column('mode', String(14), nullable=False),    # voir metier.MODES_ENC
                   Column('categorie', String(30), nullable=False),
                   Column('libelle', String(300), nullable=False),
                   Column('montant', Integer, nullable=False),    # TTC, toujours positif
                   Column('tva', Integer, default=0),             # TVA comprise (dépenses : TVA déductible)
                   Column('document_id', Integer, ForeignKey('documents.id')),
                   Column('tiers', String(200), default=''),
                   Column('utilisateur_id', Integer),
                   Column('cloture_id', Integer),
                   Column('annule', Boolean, default=False),
                   Column('recu', String(20)),                    # n° de reçu client (R-2026-0001)
                   Column('justificatif', Text),                  # photo du reçu (data URI JPEG/PNG)
                   Column('achat_id', Integer),                   # commande fournisseur réglée
                   Column('paie_id', Integer),                    # salaire versé
                   Column('avance_id', Integer),                  # avance sur salaire versée
                   Column('cree_le', DateTime, server_default=func.now()),
                   UniqueConstraint('societe_id', 'numero', name='uq_piece'))

clotures = Table('clotures', meta, _id(), _soc(),
                 Column('date', Date, nullable=False),
                 Column('utilisateur_id', Integer),
                 Column('solde_theorique', Integer, nullable=False),
                 Column('solde_compte', Integer, nullable=False),
                 Column('ecart', Integer, nullable=False),
                 Column('note', Text, default=''),
                 Column('cree_le', DateTime, server_default=func.now()))

stock_mvts = Table('stock_mvts', meta, _id(), _soc(),
                   Column('article_id', Integer, ForeignKey('articles.id'), nullable=False, index=True),
                   Column('date', Date, nullable=False),
                   Column('type', String(12), nullable=False),    # voir metier.TYPES_MVT
                   Column('quantite', Float, nullable=False),     # signée : + entrée, - sortie
                   Column('cout_unitaire', Float, default=0),
                   Column('libelle', String(300), default=''),
                   Column('document_id', Integer),
                   Column('lieu_id', Integer),                    # vide = lieu principal
                   Column('utilisateur_id', Integer),
                   Column('cree_le', DateTime, server_default=func.now()))

journal = Table('journal', meta, _id(), _soc(),
                Column('quand', DateTime, server_default=func.now()),
                Column('utilisateur_id', Integer),
                Column('action', String(60), nullable=False),
                Column('detail', String(500), default=''))

# rapprochement d'un compte avec son relevé (Orange Money, MoMo, banque…)
rapprochements = Table('rapprochements', meta, _id(), _soc(),
                       Column('date', Date, nullable=False),
                       Column('mode', String(14), nullable=False),
                       Column('solde_kit', Integer, nullable=False),
                       Column('solde_releve', Integer, nullable=False),
                       Column('ecart', Integer, nullable=False),
                       Column('note', String(300), default=''),
                       Column('utilisateur_id', Integer),
                       Column('cree_le', DateTime, server_default=func.now()))

# demandes d'un employé en attente de la décision du gérant (remise au-delà du plafond, dépense au-delà du seuil)
demandes = Table('demandes', meta, _id(), _soc(),
                 Column('type', String(10), nullable=False),      # remise | depense
                 Column('statut', String(10), nullable=False, default='attente'),  # attente | acceptee | refusee
                 Column('utilisateur_id', Integer, nullable=False),
                 Column('titre', String(200), default=''),
                 Column('detail', String(500), default=''),
                 Column('montant', Integer, default=0),
                 Column('contenu', Text, nullable=False),         # JSON : de quoi exécuter l'opération une fois acceptée
                 Column('decide_par', Integer),
                 Column('decide_le', DateTime),
                 Column('document_id', Integer),
                 Column('cree_le', DateTime, server_default=func.now()))

renouvellements = Table('renouvellements', meta, _id(), _soc(),
                        Column('licence', String(120), nullable=False, unique=True),
                        Column('ancienne_echeance', Date), Column('nouvelle_echeance', Date),
                        Column('cree_le', DateTime, server_default=func.now()))

# notifications push du gérant : un abonnement par appareil, des préférences par utilisateur
push_abonnements = Table('push_abonnements', meta, _id(), _soc(),
                         Column('utilisateur_id', Integer, ForeignKey('utilisateurs.id', ondelete='CASCADE'), nullable=False, index=True),
                         Column('endpoint', String(1000), nullable=False, unique=True),
                         Column('p256dh', String(200), nullable=False),
                         Column('auth', String(100), nullable=False),
                         Column('appareil', String(120), default=''),
                         Column('cree_le', DateTime, server_default=func.now()))

notif_reglages = Table('notif_reglages', meta,
                       Column('utilisateur_id', Integer, ForeignKey('utilisateurs.id', ondelete='CASCADE'), primary_key=True),
                       _soc(),
                       Column('ventes', Boolean, default=True),
                       Column('depenses', Boolean, default=True),
                       Column('ecarts', Boolean, default=True),
                       Column('miennes', Boolean, default=False))


# ---------------------------------------------------------------- option « Atelier »
def _article(nom='article_id'):
    return Column(nom, Integer, ForeignKey('articles.id'), nullable=False, index=True)


def _cree():
    return Column('cree_le', DateTime, server_default=func.now())


# articles.stock reste le total. stock_lieux ne tient que les lieux secondaires : le lieu principal a le reste,
# si bien qu'une société sans l'option n'a rien à y inscrire.
lieux = Table('lieux', meta, _id(), _soc(),
              Column('nom', String(120), nullable=False),
              Column('type', String(12), nullable=False),        # magasin | atelier | showroom | depot (partenaire) | defectueux
              Column('principal', Boolean, default=False),
              Column('responsable', String(120), default=''),
              Column('telephone', String(60), default=''),
              Column('commission', Float, default=0),            # % gardé par le partenaire (dépôt-vente)
              Column('client_id', Integer),                      # client facturé pour les ventes du dépôt
              Column('actif', Boolean, default=True))

stock_lieux = Table('stock_lieux', meta, _id(), _soc(), _article(),
                    Column('lieu_id', Integer, ForeignKey('lieux.id'), nullable=False),
                    Column('quantite', Float, nullable=False, default=0),
                    UniqueConstraint('article_id', 'lieu_id', name='uq_stock_lieu'))

transferts = Table('transferts', meta, _id(), _soc(),
                   Column('numero', String(40)), Column('date', Date, nullable=False),
                   Column('de_id', Integer, ForeignKey('lieux.id'), nullable=False),
                   Column('vers_id', Integer, ForeignKey('lieux.id'), nullable=False),
                   Column('note', String(500), default=''),
                   Column('utilisateur_id', Integer), _cree(),
                   UniqueConstraint('societe_id', 'numero', name='uq_transfert'))
transfert_lignes = Table('transfert_lignes', meta, _id(), _soc(),
                         Column('transfert_id', Integer, ForeignKey('transferts.id', ondelete='CASCADE'), nullable=False, index=True),
                         _article(), Column('quantite', Float, nullable=False))

fournisseurs = Table('fournisseurs', meta, _id(), _soc(),
                     Column('nom', String(200), nullable=False),
                     Column('telephone', String(60), default=''),
                     Column('email', String(160), default=''),
                     Column('adresse', String(300), default=''),
                     Column('niu', String(80), default=''),
                     Column('note', String(500), default=''),
                     Column('actif', Boolean, default=True))

# chaque prix proposé ou commandé reste : c'est l'historique qui permet de comparer
prix_fournisseurs = Table('prix_fournisseurs', meta, _id(), _soc(),
                          Column('fournisseur_id', Integer, ForeignKey('fournisseurs.id'), nullable=False, index=True),
                          _article(), Column('date', Date, nullable=False),
                          Column('prix', Integer, nullable=False),              # HT, par unité d'achat
                          Column('source', String(40), default=''), _cree())

achats = Table('achats', meta, _id(), _soc(),
               Column('numero', String(40)), Column('date', Date, nullable=False), Column('date_prevue', Date),
               Column('fournisseur_id', Integer, ForeignKey('fournisseurs.id'), nullable=False),
               Column('statut', String(12), nullable=False),     # a_valider | commande | partielle | recue | close | annulee
               Column('lieu_id', Integer),                       # lieu de réception ; vide = principal
               Column('tva', Float, default=0),                  # taux facturé par le fournisseur
               Column('total_ttc', Integer, default=0),          # commandé
               Column('recu_ttc', Integer, default=0),           # accepté à la réception : c'est ce qui est dû
               Column('recu_tva', Integer, default=0),
               Column('paye', Integer, default=0),
               Column('nb_receptions', Integer, default=0),
               Column('note', String(1000), default=''),
               Column('cree_par', Integer), _cree(),
               UniqueConstraint('societe_id', 'numero', name='uq_achat'))
achat_lignes = Table('achat_lignes', meta, _id(), _soc(),
                     Column('achat_id', Integer, ForeignKey('achats.id', ondelete='CASCADE'), nullable=False, index=True),
                     _article(), Column('quantite', Float, nullable=False),     # en unités d'achat
                     Column('unite', String(30), default=''), Column('coef', Float, default=1),
                     Column('prix', Integer, nullable=False),                  # HT par unité d'achat
                     Column('recu', Float, default=0), Column('refuse', Float, default=0))
receptions = Table('receptions', meta, _id(), _soc(),
                   Column('numero', String(40)), Column('date', Date, nullable=False),
                   Column('achat_id', Integer, ForeignKey('achats.id', ondelete='CASCADE'), nullable=False, index=True),
                   Column('note', String(500), default=''),
                   Column('utilisateur_id', Integer), _cree(),
                   UniqueConstraint('societe_id', 'numero', name='uq_reception'))
reception_lignes = Table('reception_lignes', meta, _id(), _soc(),
                         Column('reception_id', Integer, ForeignKey('receptions.id', ondelete='CASCADE'), nullable=False, index=True),
                         Column('achat_ligne_id', Integer, ForeignKey('achat_lignes.id', ondelete='CASCADE'), nullable=False),
                         Column('attendu', Float, nullable=False),
                         Column('recu', Float, nullable=False), Column('refuse', Float, default=0))

# fiche technique : ce qu'il faut pour fabriquer une pièce
fiches = Table('fiches', meta, _id(), _soc(), _article(),
               Column('minutes', Integer, default=0),
               Column('main_oeuvre', Integer, default=0),        # prix à la pièce ; 0 = minutes x coût horaire
               Column('autres', Integer, default=0),             # broderie, livraison, sous-traitance…
               Column('note', String(1000), default=''),
               UniqueConstraint('article_id', name='uq_fiche'))
fiche_lignes = Table('fiche_lignes', meta, _id(), _soc(),
                     Column('fiche_id', Integer, ForeignKey('fiches.id', ondelete='CASCADE'), nullable=False, index=True),
                     _article(), Column('quantite', Float, nullable=False))

artisans = Table('artisans', meta, _id(), _soc(),
                 Column('nom', String(120), nullable=False),
                 Column('telephone', String(60), default=''),
                 Column('metier', String(80), default=''),
                 Column('actif', Boolean, default=True))

ordres = Table('ordres', meta, _id(), _soc(),
               Column('numero', String(40)), Column('date', Date, nullable=False), Column('date_limite', Date),
               _article(), Column('quantite', Float, nullable=False),
               Column('document_id', Integer),                   # commande client d'origine
               Column('artisan_id', Integer, ForeignKey('artisans.id')),
               Column('statut', String(12), nullable=False),     # prevu | en_cours | termine | annule
               Column('lieu_id', Integer),                       # d'où sortent les matières ; vide = principal
               Column('lieu_entree_id', Integer),                # où entrent les pièces finies ; vide = principal
               Column('produit', Float, default=0), Column('rebuts', Float, default=0),
               Column('minutes', Integer, default=0),            # temps prévu pour tout l'ordre
               Column('main_oeuvre', Integer, default=0),        # par pièce
               Column('autres', Integer, default=0),             # par pièce
               Column('cout_total', Integer, default=0),
               Column('termine_le', Date),
               Column('note', String(1000), default=''),
               Column('cree_par', Integer), _cree(),
               UniqueConstraint('societe_id', 'numero', name='uq_ordre'))
ordre_lignes = Table('ordre_lignes', meta, _id(), _soc(),
                     Column('ordre_id', Integer, ForeignKey('ordres.id', ondelete='CASCADE'), nullable=False, index=True),
                     _article(), Column('prevu', Float, nullable=False),
                     Column('utilise', Float, default=0),
                     Column('chutes', Float, default=0),         # part perdue de la quantité utilisée
                     Column('cout_unitaire', Float, default=0))


# ---------------------------------------------------------------- pilotage : budget, paie, immobilisations, relances
budgets = Table('budgets', meta, _id(), _soc(),
                Column('annee', Integer, nullable=False), Column('mois', Integer, nullable=False),
                Column('rubrique', String(30), nullable=False),   # 'ca' (ventes HT) ou une rubrique de dépense
                Column('montant', Integer, nullable=False),
                UniqueConstraint('societe_id', 'annee', 'mois', 'rubrique', name='uq_budget'))

personnel = Table('personnel', meta, _id(), _soc(),
                  Column('nom', String(120), nullable=False),
                  Column('poste', String(80), default=''),
                  Column('telephone', String(60), default=''),
                  Column('date_entree', Date), Column('date_sortie', Date),
                  Column('salaire', Integer, nullable=False, default=0),   # net mensuel convenu
                  Column('mode', String(14), default='especes'),           # compte utilisé d'habitude pour le payer
                  Column('actif', Boolean, default=True), _cree())

# ce que l'employé doit encore = avances versées - retenues faites dans les paies
avances = Table('avances', meta, _id(), _soc(),
                Column('personnel_id', Integer, ForeignKey('personnel.id'), nullable=False, index=True),
                Column('date', Date, nullable=False),
                Column('montant', Integer, nullable=False),
                Column('motif', String(200), default=''),
                Column('annulee', Boolean, default=False), _cree())

paies = Table('paies', meta, _id(), _soc(),
              Column('personnel_id', Integer, ForeignKey('personnel.id'), nullable=False, index=True),
              Column('mois', String(7), nullable=False),          # 2026-12
              Column('salaire', Integer, nullable=False),
              Column('primes', Integer, default=0),
              Column('retenues', Integer, default=0),             # absences, casse…
              Column('avances', Integer, default=0),              # avances reprises ce mois
              Column('net', Integer, nullable=False),
              Column('paye', Integer, default=0),
              Column('note', String(200), default=''), _cree(),
              UniqueConstraint('personnel_id', 'mois', name='uq_paie'))

immobilisations = Table('immobilisations', meta, _id(), _soc(),
                        Column('numero', String(20)), Column('nom', String(200), nullable=False),
                        Column('categorie', String(20), nullable=False),
                        Column('date', Date, nullable=False),              # mise en service
                        Column('valeur', Integer, nullable=False),         # HT
                        Column('duree', Integer, nullable=False),          # années ; 0 = ne s'amortit pas (terrain)
                        Column('emplacement', String(120), default=''),
                        Column('responsable', String(120), default=''),
                        Column('serie', String(80), default=''),
                        Column('etat', String(10), default='service'),     # service | panne | sorti
                        Column('sortie_le', Date), Column('sortie_motif', String(200), default=''),
                        Column('tresorerie_id', Integer),                  # dépense d'investissement d'origine
                        _cree(), UniqueConstraint('societe_id', 'numero', name='uq_immo'))

relances = Table('relances', meta, _id(), _soc(),
                 Column('client_id', Integer, ForeignKey('clients.id'), nullable=False, index=True),
                 Column('date', Date, nullable=False), Column('montant', Integer, default=0),
                 Column('message', String(1000), default=''),
                 Column('promesse', Date),                         # date à laquelle le client promet de payer
                 Column('utilisateur_id', Integer), _cree())

# bonnes pratiques que le kit ne peut pas vérifier seul : le gérant les coche
pratiques = Table('pratiques', meta, _id(), _soc(),
                  Column('code', String(30), nullable=False), Column('fait_le', Date, nullable=False),
                  UniqueConstraint('societe_id', 'code', name='uq_pratique'))

Index('ix_doc_soc_type', documents.c.societe_id, documents.c.type, documents.c.date)
Index('ix_treso_soc_date', tresorerie.c.societe_id, tresorerie.c.date)

_moteur = None


def _migrer(e):
    """create_all ne touche pas aux tables existantes : ajoute les colonnes arrivées depuis, avec leur valeur par défaut."""
    from sqlalchemy import inspect, text
    insp = inspect(e)
    pg = e.dialect.name == 'postgresql'
    ordres = []
    existantes = {nom: {c['name'] for c in cols} for (_, nom), cols in insp.get_multi_columns().items()}
    for t in meta.sorted_tables:
        presentes = existantes[t.name]
        for c in t.columns:
            if c.name in presentes:
                continue
            sql = f'ALTER TABLE {t.name} ADD COLUMN {"IF NOT EXISTS " if pg else ""}{c.name} {c.type.compile(dialect=e.dialect)}'
            v = c.default.arg if c.default is not None and c.default.is_scalar else None
            if v is not None:
                sql += ' DEFAULT ' + (('true' if v else 'false') if isinstance(v, bool) and pg else str(int(v)) if isinstance(v, bool)
                                      else str(v) if isinstance(v, (int, float)) else "'" + str(v).replace("'", "''") + "'")
            ordres.append(sql)
    if 'uq_recu' not in {i['name'] for i in insp.get_indexes('tresorerie')}:
        ordres.append('CREATE UNIQUE INDEX IF NOT EXISTS uq_recu ON tresorerie (societe_id, recu)')
    if ordres:
        with e.begin() as cx:
            for sql in ordres:
                cx.execute(text(sql))


def moteur():
    global _moteur
    if _moteur is None:
        url = _url()
        kw = {'pool_pre_ping': True}
        if url.startswith('sqlite'):
            kw = {'connect_args': {'check_same_thread': False}}
        else:
            # fonctions serverless + pooler Supabase (mode transaction) : pas de pool local, pas de requêtes préparées
            from sqlalchemy.pool import NullPool
            kw.update(poolclass=NullPool, connect_args={'prepare_threshold': None})
        _moteur = create_engine(url, **kw)
        meta.create_all(_moteur)
        _migrer(_moteur)
        if _moteur.dialect.name == 'postgresql':
            # défense en profondeur (Supabase) : RLS activé, le rôle propriétaire de l'appli n'est pas concerné
            from sqlalchemy import text
            with _moteur.begin() as cx:
                for t in meta.sorted_tables:
                    cx.execute(text(f'alter table {t.name} enable row level security'))
    return _moteur


def reinitialiser(url=None):
    """Tests : repart sur une base neuve."""
    global _moteur
    if url:
        os.environ['DATABASE_URL'] = url
    _moteur = None
    return moteur()
