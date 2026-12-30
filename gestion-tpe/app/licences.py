"""Licences Chariow du kit de gestion.

Le produit Chariow est de type « Licence », 1 activation, activation requise, validité 12 mois.
- Création de l'espace : la clé est activée avec l'identifiant `gestion:<RAISON SOCIALE>` et
  enregistrée dans la table societes (une clé = une société, contrainte d'unicité).
- Renouvellement : une nouvelle clé du produit est activée avec `gestion-renouvellement:<id société>`
  et prolonge l'échéance d'un an.
- Offre : le produit Chariow de la clé dit si elle ouvre l'offre Standard ou Équipe (nombre d'employés). Une clé
  « passage » ouvre l'offre Équipe sans changer l'échéance.
Mode démonstration (MODE_DEMO=1 et pas de CHARIOW_API_KEY) : toute clé « DEMO-… » est acceptée.
"""
import os
from datetime import date, datetime

import httpx
from urllib.parse import quote

API = 'https://api.chariow.com/v1'


class ErreurLicence(Exception):
    pass


NOMS = {'standard': 'Standard', 'equipe': 'Équipe'}
# (nature, offre) : variable d'environnement du produit Chariow, identifiant par défaut
PRODUITS = {('kit', 'standard'): ('PRODUIT_KIT', 'prd_zi4o2op2'),
            ('renouvellement', 'standard'): ('PRODUIT_RENOUVELLEMENT', 'prd_qfzj5afs'),
            ('kit', 'equipe'): ('PRODUIT_EQUIPE', ''),
            ('renouvellement', 'equipe'): ('PRODUIT_EQUIPE_RENOUVELLEMENT', ''),
            ('passage', 'equipe'): ('PRODUIT_EQUIPE_PASSAGE', '')}
PROCHE = 60    # jours avant l'échéance : un renouvellement Équipe s'applique alors tout de suite


def produit(nature, offre):
    variable, defaut = PRODUITS[nature, offre]
    return os.environ.get(variable, '').strip() or defaut


def lien(nature, offre):
    """Page d'achat Chariow du produit, ou '' s'il n'est pas encore en vente."""
    boutique, p = os.environ.get('URL_BOUTIQUE', 'https://chariow.com'), produit(nature, offre)
    if not p:
        return boutique if demo() else ''
    return boutique.rsplit('/', 1)[0] + '/' + p if '/prd_' in boutique else boutique


def max_employes(offre):
    return int(os.environ.get('MAX_EMPLOYES_EQUIPE', 10) if offre == 'equipe' else os.environ.get('MAX_EMPLOYES', 2))


def offre_active(soc, jour=None):
    if soc['offre_suivante'] and soc['offre_suivante_le'] <= (jour or date.today()):
        return soc['offre_suivante']
    return soc['offre'] or 'standard'


def _reconnaitre(id_produit):
    for cle in PRODUITS:
        if id_produit and id_produit == produit(*cle):
            return cle
    raise ErreurLicence('Cette clé vient d’un autre produit : elle n’ouvre pas le Kit Gestion TPE.')


def _reconnaitre_demo(cle):
    cle = cle.upper()
    nature = 'passage' if 'PASSAGE' in cle else 'renouvellement' if 'RENOUV' in cle else 'kit'
    return nature, 'equipe' if 'EQUIPE' in cle or nature == 'passage' else 'standard'


def _cle_api():
    return os.environ.get('CHARIOW_API_KEY', '')


def demo():
    return os.environ.get('MODE_DEMO') == '1' and not _cle_api()


def _get(chemin):
    r = httpx.get(f'{API}{chemin}', headers={'Authorization': f'Bearer {_cle_api()}'}, timeout=15)
    if r.status_code == 404:
        raise ErreurLicence('Clé de licence inconnue. Vérifiez la clé reçue après votre achat.')
    if r.status_code >= 400:
        raise ErreurLicence('Vérification de la licence impossible pour le moment. Réessayez dans quelques minutes.')
    return r.json()


def _date(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace('Z', '+00:00')).date()
    except ValueError:
        return None


def verifier_neuve(cle):
    """Vérifie qu'une clé est valide et pas encore activée. Retourne {'cle', 'expire', 'nature', 'offre'}."""
    cle = (cle or '').strip()
    if not cle:
        raise ErreurLicence('Saisissez votre clé de licence.')
    if demo():
        if not cle.upper().startswith('DEMO-'):
            raise ErreurLicence('Mode démonstration : utilisez une clé commençant par DEMO-.')
        nature, offre = _reconnaitre_demo(cle)
        return {'cle': cle, 'expire': None, 'nature': nature, 'offre': offre}
    if not _cle_api():
        raise ErreurLicence('Service non configuré (clé API Chariow manquante).')
    data = _get(f'/licenses/{quote(cle, safe="")}')['data']
    if data.get('revoked_at') or data.get('status') == 'revoked':
        raise ErreurLicence('Cette licence a été révoquée.')
    if data.get('is_expired'):
        raise ErreurLicence('Cette licence a expiré.')
    if (data.get('activations') or {}).get('count', 0) > 0:
        raise ErreurLicence('Cette clé a déjà été utilisée. Connectez-vous avec votre identifiant.')
    nature, offre = _reconnaitre((data.get('product') or {}).get('id'))
    return {'cle': cle, 'expire': _date(data.get('expires_at')), 'nature': nature, 'offre': offre}


def activer(cle, identifiant_appareil):
    if demo():
        return
    r = httpx.post(f'{API}/licenses/{quote(cle, safe="")}/activate', headers={'Authorization': f'Bearer {_cle_api()}'},
                   json={'device_identifier': identifiant_appareil[:190]}, timeout=15)
    if r.status_code >= 400:
        msg = (r.json() or {}).get('message', '') if r.headers.get('content-type', '').startswith('application/json') else ''
        if 'does not require activation' in msg:
            raise ErreurLicence("Configuration Chariow : activez l'option « activation requise » sur le produit.")
        raise ErreurLicence('Cette clé a déjà été utilisée.')


def echeance(expire, depuis=None):
    """Échéance retenue : celle de Chariow si elle existe, sinon un an après `depuis`."""
    if expire:
        return expire
    d = depuis or date.today()
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 février
        return d.replace(year=d.year + 1, day=28)


class AConfirmer(ErreurLicence):
    """La clé ferait baisser l'offre : le gérant doit le confirmer avant que la clé soit utilisée."""


def prolonger(soc, info, confirme=False, jour=None):
    """Ce qu'une clé change pour un espace existant : valeurs à écrire dans `societes`. Rien n'est encore activé."""
    jour = jour or date.today()
    active = offre_active(soc, jour)
    prevue = bool(soc['offre_suivante']) and soc['offre_suivante_le'] > jour     # changement d'offre à venir
    finale = soc['offre_suivante'] if prevue else active
    if info['nature'] == 'passage':
        if soc['expire_le'] < jour:
            raise ErreurLicence('Votre abonnement a expiré : utilisez une clé de renouvellement. Celle-ci n’a pas été utilisée.')
        if active == 'equipe':
            raise ErreurLicence('Votre espace a déjà l’offre Équipe. Cette clé n’a pas été utilisée.')
        fin = echeance(None, jour)     # un passage couvre un an au plus
        reprend = finale == 'standard' and soc['expire_le'] > fin
        garde = prevue and finale == 'equipe' and soc['offre_suivante_le'] > fin
        if garde:
            raise ErreurLicence(f'L’offre Équipe est déjà prévue à partir du {soc["offre_suivante_le"]:%d/%m/%Y}. Cette clé n’a pas été utilisée.')
        return {'offre': 'equipe', 'offre_suivante': 'standard' if reprend else '', 'offre_suivante_le': fin if reprend else None}
    depart = max(soc['expire_le'], jour)
    v = {'expire_le': echeance(None, depart), 'offre': active,
         'offre_suivante': finale if prevue else '', 'offre_suivante_le': soc['offre_suivante_le'] if prevue else None}
    if info['offre'] == 'equipe' and (info['nature'] == 'kit' or (depart - jour).days <= PROCHE):
        return {**v, 'offre': 'equipe', 'offre_suivante': '', 'offre_suivante_le': None}
    if info['offre'] == finale:
        return v
    if prevue:
        raise ErreurLicence(f'Un changement d’offre est déjà prévu le {soc["offre_suivante_le"]:%d/%m/%Y}. '
                            'Cette clé n’a pas été utilisée : gardez-la pour après cette date.')
    if info['offre'] == 'standard' and not confirme:
        raise AConfirmer(f'Cette clé est pour l’offre Standard ({max_employes("standard")} employés). Elle n’a pas encore été utilisée.')
    if depart <= jour:
        return {**v, 'offre': info['offre']}
    return {**v, 'offre_suivante': info['offre'], 'offre_suivante_le': depart}
