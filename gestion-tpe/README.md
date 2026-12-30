# Account's — Kit Gestion TPE (SYSCOHADA)

Application web de gestion pour les TPE des 17 pays de l'espace OHADA, ouverte avec une clé de licence Chariow.
Produit indépendant du prévisionnel (même dépôt pour l'instant, dossier `gestion-tpe/`, site séparé).

## Fonctions de la V1

| Module | Contenu |
|---|---|
| Accès | Activation de la clé Chariow (verrouillée sur la société), compte gérant (mot de passe), jusqu'à 2 employés avec l'offre Standard et 10 avec l'offre Équipe (code PIN), blocage 15 min après 5 essais ratés |
| Ma société | Raison sociale, forme, pays (devise et TVA), RCCM, NIU/IFU, régime, logo, 2 couleurs, mentions de bas de facture |
| Clients, articles | Fichier clients avec reste dû, catalogue produits/services, TVA par article, stock d'ouverture |
| Vente au comptoir | Panier tactile : crée la facture validée, sort le stock, encaisse (espèces, Mobile Money, banque). Prix imposés par le catalogue pour les employés |
| Devis, factures, avoirs | Devis numérotés D-AAAA-0001, transformation en facture, factures F-AAAA-0001 numérotées à la validation sans trou, non modifiables ensuite, annulation par avoir AV-AAAA-0001 (stock remis), règlements partiels, PDF à la charte du client, partage WhatsApp |
| Caisse | Dépenses et recettes par rubrique, soldes par mode, clôture du jour avec écart (excédent ou manquant passé en écriture), mouvements figés après clôture |
| Stocks | Entrées d'achat (coût moyen pondéré, dépense enregistrée si payée), sorties automatiques, vente bloquée si stock insuffisant, alerte de seuil, inventaire avec écarts valorisés |
| Livres | Livre des recettes et livre des dépenses (système minimal de trésorerie du SYSCOHADA révisé), récapitulatif par rubrique, TVA collectée / déductible / à reverser (estimation), export Excel du mois ou de l'année |
| Tableau de bord | CA HT, marge, encaissé, dépensé, impayés, TVA, soldes, valeur du stock, écarts de caisse, stock bas, ventes par vendeur, marge par article |
| Contrôle | Historique non modifiable de toutes les actions, export complet des données en Excel |
| Abonnement | Échéance reprise de Chariow (ou 1 an), rappel 30 jours avant, lecture seule après expiration (consultation et export restent possibles), renouvellement par nouvelle clé |

## Option « Atelier » (à activer dans Ma société)

Pour les ateliers, revendeurs multi-lieux et créateurs. Désactivée, elle n'apparaît nulle part.

| Module | Contenu |
|---|---|
| Achats | Fournisseurs, prix comparés et historique, commande BCF (validée par le gérant si elle vient d'un employé), réception BR par une autre personne que l'acheteur, écarts et refus signalés, paiement plafonné à ce qui a été accepté |
| Réapprovisionnement | Stock mini et maxi, commande groupée par fournisseur, unité d'achat convertie (1 rouleau = 50 mètres) |
| Fabrication | Fiche technique et coût de revient par modèle, ordre OF lié à une commande ou au stock, couturier, délai, matières sorties, rebuts et chutes, charge par personne |
| Lieux | Atelier, boutiques, dépôts : stock et responsable par lieu, transferts T numérotés, inventaire par lieu |
| Dépôt-vente | Liste de colisage, ventes déclarées facturées au partenaire au prix de vente moins sa commission, reversements, retour des invendus |
| Articles | Nature du stock, tailles et couleurs, étiquettes QR (24 par A4), vente au scan |
| Stock ancien | Invendus de 6 et 12 mois, défectueux à part, soldes et pertes décidées par le gérant |

`articles.stock` est le stock total ; `stock_lieux` ne contient que les lieux secondaires (lieu principal = total moins les autres).
`app/static/jsqr.js` : jsQR 1.4.0 (licence Apache 2.0), chargé seulement si le navigateur ne lit pas les QR lui-même.

## Pilotage et organisation (gérant seulement)

| Module | Contenu |
|---|---|
| Fonctions | Chaque employé est polyvalent, caissier, vendeur, magasinier, acheteur ou chef d'atelier (`app/droits.py`). Pour une fonction précise, toute page non prévue est refusée. Une même personne ne peut pas commander, réceptionner et payer, sauf un gérant sans employé ou si le gérant désactive la règle dans Ma société (signalé dans Contrôles) |
| Créances | Retards par ancienneté, relance WhatsApp avec message prêt, promesses de paiement |
| Budget | Prévu et réalisé par rubrique, du mois et depuis janvier |
| Paie | Personnel, avances reprises sur le salaire, état à signer, reçu. Pas de cotisations sociales ni d'impôt sur les salaires |
| Immobilisations | Registre des biens, amortissement linéaire au prorata, sortie d'un bien |
| Organisation | 12 modèles en Word et PDF (procédures, fiches de poste, règlement intérieur, avance, dépôt-vente), liste de bonnes pratiques |

Les prix d'achat, la valeur du stock et les salaires ne sont pas montrés aux employés.

## Licence Chariow

Créer un produit **Licence** : activation requise, 1 activation maximum, validité 12 mois. Créer un second produit
Licence identique pour le **renouvellement**. À la création de l'espace, la clé est activée avec l'identifiant
`gestion:<RAISON SOCIALE>` ; un renouvellement avec `gestion-renouvellement:<n° d'espace>`.

### Offres

Le produit Chariow de la clé donne l'offre (`app/licences.py`). Une clé d'un autre produit de la boutique est refusée.

| Produit Chariow | Variable | Effet |
|---|---|---|
| Kit 1 an | `PRODUIT_KIT` (défaut `prd_zi4o2op2`) | Ouvre un espace, offre Standard |
| Renouvellement | `PRODUIT_RENOUVELLEMENT` (défaut `prd_qfzj5afs`) | + 1 an, offre Standard |
| Kit Équipe 1 an | `PRODUIT_EQUIPE` | Ouvre un espace, offre Équipe |
| Renouvellement Équipe | `PRODUIT_EQUIPE_RENOUVELLEMENT` | + 1 an, offre Équipe (tout de suite à moins de 60 jours de l'échéance, sinon à l'échéance) |
| Passage à Équipe | `PRODUIT_EQUIPE_PASSAGE` | Offre Équipe jusqu'à l'échéance, un an au plus |

Tant qu'une variable est vide, le produit n'est pas proposé. Un renouvellement Standard fait revenir à Standard à
l'échéance, après confirmation. Au-delà de la limite, les employés les plus récents sont suspendus.
En démonstration : `DEMO-EQUIPE-…`, `DEMO-RENOUV-…`, `DEMO-EQUIPE-RENOUV-…`, `DEMO-PASSAGE-…`.

## Mise en ligne (Vercel + Supabase)

1. **Base de données** : créer un projet Supabase (formule gratuite), puis copier l'URL de connexion
   « Transaction pooler » (port 6543). Les tables sont créées automatiquement au premier lancement.
   Sauvegardes : quotidiennes sur la formule Pro de Supabase ; en formule gratuite, faire un export régulier.
2. **Vercel** : nouveau projet à partir du même dépôt GitHub, avec **Root Directory = `gestion-tpe`**.
3. Variables d'environnement :

| Variable | Valeur |
|---|---|
| `DATABASE_URL` | URL Supabase (postgresql://…) |
| `SECRET_KEY` | longue chaîne aléatoire (ne jamais la changer ensuite, sinon tout le monde est déconnecté) |
| `CHARIOW_API_KEY` | clé API Chariow (sans elle et avec `MODE_DEMO=1`, les clés `DEMO-…` sont acceptées) |
| `URL_BOUTIQUE` | lien de la page Chariow du kit |
| `MAX_EMPLOYES` | employés de l'offre Standard, 2 par défaut |
| `MAX_EMPLOYES_EQUIPE` | employés de l'offre Équipe, 10 par défaut |
| `PRODUIT_…` | identifiants Chariow des offres, voir ci-dessus |
| `MODE_DEMO` | `1` uniquement pour tester |

## Lancer en local et tester

```bash
pip install -r requirements.txt pytest
MODE_DEMO=1 HTTPS=0 uvicorn app.main:app --reload     # base SQLite gestion.db
python -m pytest -q tests                              # SQLite
TEST_PG=postgresql+psycopg://… python -m pytest -q tests  # PostgreSQL
```

## Limites connues

- Le kit ne remplace pas les systèmes de facturation certifiée là où ils sont obligatoires (e-MECeF au Bénin,
  FNE en Côte d'Ivoire…). La TVA affichée est une estimation à faire valider par le comptable.
- La paie suit les paiements, elle ne remplace ni le bulletin de paie ni les déclarations. Les durées d'amortissement
  et les modèles de documents sont à faire valider par un professionnel.
- Avoir total uniquement (pas d'avoir partiel) ; pas de mode hors connexion pour les données.
