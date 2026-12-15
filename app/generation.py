"""Préparation commune d'une génération (thème, logo) pour l'accès Chariow et l'espace participants."""
import os
import tempfile
from pathlib import Path

from .moteur.formulaire import ErreurSaisie
from .moteur.service import generer_livrables

MARQUE = os.environ.get('MARQUE', "Réalisé avec Account's")
POLICES = ['Calibri', 'Arial', 'Century Gothic', 'Verdana', 'Trebuchet MS', 'Georgia', 'Cambria', 'Times New Roman']


def theme_depuis(primaire, secondaire, police, filigrane=None):
    t = {'primaire': primaire if primaire.startswith('#') and len(primaire) == 7 else '#331C77',
         'secondaire': secondaire if secondaire.startswith('#') and len(secondaire) == 7 else '#FF2FED',
         'police': police if police in POLICES else 'Calibri', 'marque': MARQUE}
    if filigrane:
        t['filigrane'] = filigrane
    return t


async def produire(d, theme, logo=None):
    """Retourne (nom_zip, octets, resume). Lève ErreurSaisie si la saisie ou le logo sont invalides."""
    with tempfile.TemporaryDirectory() as tmp:
        if logo is not None and logo.filename:
            contenu = await logo.read()
            if len(contenu) > 3 * 1024 * 1024:
                raise ErreurSaisie('Logo trop lourd (3 Mo maximum).')
            ext = '.png' if contenu[:4] == b'\x89PNG' else '.jpg' if contenu[:2] == b'\xff\xd8' else None
            if not ext:
                raise ErreurSaisie('Logo : formats acceptés PNG ou JPG.')
            chemin = Path(tmp) / f'logo{ext}'; chemin.write_bytes(contenu); theme['logo'] = str(chemin)
        return generer_livrables(d, theme)


def contexte_outil(societe_liee=None, **extra):
    """Variables du gabarit outil.html (formulaire du prévisionnel)."""
    import json
    from .moteur.formulaire import CATEGORIES, COMPTES, FRAIS_DEMARRAGE, PAYS
    pays = sorted(({'code': k, **v} for k, v in PAYS.items()), key=lambda p: p['nom'])
    return {'pays': pays, 'pays_json': json.dumps(PAYS, ensure_ascii=False), 'polices': POLICES,
            'societe_liee': societe_liee,
            'listes_json': json.dumps({
                'comptes': [[c, l] for c, l in COMPTES],
                'categories': [[k, v[0], v[2]] for k, v in CATEGORIES.items()],
                'frais': [[k, v[1]] for k, v in FRAIS_DEMARRAGE.items()] + [['autre', 'Autres frais de démarrage']],
            }, ensure_ascii=False), **extra}
