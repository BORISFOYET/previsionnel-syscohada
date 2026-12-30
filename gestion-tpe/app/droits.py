"""Ce que chaque fonction peut faire. Le gérant peut tout ; un employé « polyvalent » garde les droits d'origine du kit."""

TOUS = frozenset({'vendre', 'caisse', 'stock', 'transferer', 'acheter', 'recevoir', 'fabriquer'})
FONCTIONS = {
    '': ('Polyvalent', 'Vend, encaisse, tient la caisse et participe au stock et à l’atelier.', TOUS),
    'caissier': ('Caissier', 'Vend, encaisse, enregistre les dépenses et clôture la caisse. Ne voit ni le stock ni les achats.',
                 frozenset({'vendre', 'caisse'})),
    'vendeur': ('Vendeur', 'Vend et prend les commandes. Ne sort pas d’argent et ne clôture pas la caisse.', frozenset({'vendre'})),
    'magasinier': ('Magasinier', 'Contrôle les livraisons, transfère le stock et imprime les étiquettes. Ne vend pas et ne commande pas.',
                   frozenset({'stock', 'transferer', 'recevoir'})),
    'acheteur': ('Acheteur', 'Prépare les commandes aux fournisseurs. Ne contrôle pas les livraisons et ne paie pas.',
                 frozenset({'stock', 'acheter'})),
    'chef_atelier': ('Chef d’atelier', 'Lance et termine les fabrications, transfère les matières. Ne vend pas.',
                     frozenset({'stock', 'transferer', 'fabriquer'})),
}
RESERVEES_ATELIER = ('magasinier', 'acheteur', 'chef_atelier')   # sans l'option Atelier, elles n'auraient rien à faire

# (méthode, début de chemin) -> droits dont un suffit. La première ligne qui correspond l'emporte ;
# un chemin absent de la liste est refusé aux fonctions spécialisées.
REGLES = [
    ('*', '/motdepasse', TOUS), ('*', '/demandes', TOUS), ('*', '/tresorerie/', TOUS), ('*', '/recherche', TOUS), ('*', '/tableau', TOUS),
    ('*', '/vente', {'vendre'}), ('*', '/documents', {'vendre'}), ('*', '/clients', {'vendre'}), ('*', '/recus/', {'vendre'}),
    ('*', '/caisse', {'caisse'}),
    ('*', '/articles', {'vendre', 'stock'}), ('*', '/stocks', {'stock'}),
    ('GET', '/achats/nouveau', {'acheter'}), ('GET', '/achats', {'acheter', 'recevoir'}), ('GET', '/receptions/', {'acheter', 'recevoir'}),
    ('POST', '/achats/', {'recevoir'}), ('POST', '/achats', {'acheter'}),
    ('*', '/fabrication', {'fabriquer'}), ('*', '/lieux', {'stock'}), ('*', '/transferts', {'transferer'}),
]


def de(u):
    if u['role'] == 'gerant':
        return TOUS
    return FONCTIONS.get(u.get('fonction') or '', FONCTIONS[''])[2]


def libelle(u):
    return 'Gérant' if u['role'] == 'gerant' else FONCTIONS.get(u['fonction'] or '', FONCTIONS[''])[0]


def autorise(u, methode, chemin):
    if u['role'] == 'gerant' or not (u.get('fonction') or ''):
        return True
    for m, debut, requis in REGLES:
        if (m == '*' or m == methode) and chemin.startswith(debut):
            return bool(de(u) & set(requis))
    return False


def accueil(u, soc):
    """Première page utile après la connexion, toujours autorisée."""
    if u['role'] == 'gerant':
        return '/tableau'
    d = de(u)
    if 'vendre' in d:
        return '/vente'
    if soc['atelier']:
        return '/fabrication' if 'fabriquer' in d else '/achats'
    return '/stocks'
