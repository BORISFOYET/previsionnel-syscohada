"""Base de données de l'espace participants (séminaires Account's).

Production : PostgreSQL (Supabase) via PARTICIPANTS_DATABASE_URL, tables dans le schéma PARTICIPANTS_SCHEMA.
Local et tests : SQLite (fichier participants.db, ou l'URL donnée).
Aucune donnée personnelle n'est stockée dans le dépôt : les participants sont ajoutés depuis la page admin.
"""
import datetime as dt
import hashlib
import os
import re
import secrets

from sqlalchemy import (Column, DateTime, ForeignKey, Integer, LargeBinary, MetaData, String, Table, Text, create_engine,
                        delete, func, insert, select, update)

SCHEMA = os.environ.get('PARTICIPANTS_SCHEMA') or None
meta = MetaData(schema=SCHEMA)

participants = Table(
    'participants', meta,
    Column('id', Integer, primary_key=True),
    Column('nom', String(160), nullable=False),
    Column('civilite', String(10), default=''),            # « M. », « Mme » ou vide
    Column('telephone', String(20), nullable=False),        # chiffres seulement, avec indicatif (237…)
    Column('email', String(200), default=''),
    Column('code', String(20), nullable=False, unique=True),
    Column('formation', String(40), nullable=False),        # clé de la formation dans content/participants.yml
    Column('statut', String(10), default='actif', nullable=False),  # actif | bloque
    Column('appareil', String(64)),                          # empreinte (sha256) du jeton de l'appareil lié
    Column('appareil_info', String(300), default=''),
    Column('appareil_le', DateTime),
    Column('societe', String(180)),                          # société liée au prévisionnel (raison sociale normalisée)
    Column('societe_le', DateTime),
    Column('nb_connexions', Integer, default=0, nullable=False),
    Column('derniere_connexion', DateTime),
    Column('nb_generations', Integer, default=0, nullable=False),
    Column('cree_le', DateTime, server_default=func.now()),
)

evenements = Table(
    'evenements', meta,
    Column('id', Integer, primary_key=True),
    Column('participant_id', Integer, ForeignKey(participants.c.id, ondelete='SET NULL'), index=True),
    Column('type', String(40), nullable=False),
    Column('detail', Text, default=''),
    Column('ip', String(64), default=''),
    Column('navigateur', String(300), default=''),
    Column('le', DateTime, server_default=func.now(), index=True),
)

fichiers = Table(  # fichiers privés déposés depuis l'admin (signature et cachet de l'attestation)
    'fichiers', meta,
    Column('cle', String(40), primary_key=True),
    Column('contenu', LargeBinary, nullable=False),
    Column('le', DateTime, server_default=func.now()),
)

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # sans 0/O ni 1/I


class NonConfiguree(RuntimeError):
    pass


def _url():
    url = os.environ.get('PARTICIPANTS_DATABASE_URL')
    if not url:
        if os.environ.get('VERCEL'):  # disque non persistant : on refuse plutôt que de perdre les accès
            raise NonConfiguree('PARTICIPANTS_DATABASE_URL manquante')
        url = 'sqlite:///participants.db'
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    if url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url


_moteur = None


def moteur():
    global _moteur
    if _moteur is None:
        url = _url()
        if url.startswith('sqlite'):
            kw = {'connect_args': {'check_same_thread': False}}
        else:
            from sqlalchemy.pool import NullPool
            kw = {'poolclass': NullPool, 'pool_pre_ping': True, 'connect_args': {'prepare_threshold': None}}
        _moteur = create_engine(url, **kw)
        meta.create_all(_moteur)
    return _moteur


def reinitialiser(url=None):
    global _moteur
    if url:
        os.environ['PARTICIPANTS_DATABASE_URL'] = url
    _moteur = None
    return moteur()


# ---- utilitaires ----
def maintenant():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0, tzinfo=None)


def chiffres(tel):
    return re.sub(r'\D', '', tel or '')


def normaliser_tel(tel, indicatif='237'):
    d = chiffres(tel)
    if d.startswith('00'):
        d = d[2:]
    if len(d) == 9 and indicatif:  # numéro local camerounais (6XX XX XX XX)
        d = indicatif + d
    return d


def meme_tel(a, b):
    """Compare deux numéros sur leurs 9 derniers chiffres (indicatif saisi ou non)."""
    a, b = chiffres(a), chiffres(b)
    return len(a) >= 8 and len(b) >= 8 and a[-9:] == b[-9:]


def normaliser_code(code):
    return re.sub(r'[^A-Z0-9]', '', (code or '').upper())


def nouveau_code(prefixe='BP'):
    corps = ''.join(secrets.choice(ALPHABET) for _ in range(8))
    return f'{prefixe}-{corps[:4]}-{corps[4:]}'


def empreinte(jeton):
    return hashlib.sha256((jeton or '').encode()).hexdigest()


# ---- requêtes ----
def tous():
    with moteur().connect() as cx:
        return [dict(r._mapping) for r in cx.execute(select(participants).order_by(participants.c.nom))]


def par_id(pid):
    with moteur().connect() as cx:
        r = cx.execute(select(participants).where(participants.c.id == pid)).first()
        return dict(r._mapping) if r else None


def par_code(code):
    c = normaliser_code(code)
    if not c:
        return None
    for p in tous():  # quelques dizaines de lignes au plus : on compare sans les tirets
        if normaliser_code(p['code']) == c:
            return p
    return None


def ajouter(nom, telephone, email, formation, prefixe='BP'):
    with moteur().begin() as cx:
        existants = {normaliser_code(r[0]) for r in cx.execute(select(participants.c.code))}
        code = nouveau_code(prefixe)
        while normaliser_code(code) in existants:
            code = nouveau_code(prefixe)
        r = cx.execute(insert(participants).values(
            nom=nom.strip().upper(), telephone=normaliser_tel(telephone), email=(email or '').strip().lower(),
            code=code, formation=formation, statut='actif', nb_connexions=0, nb_generations=0))
        return r.inserted_primary_key[0]


def modifier(pid, **valeurs):
    with moteur().begin() as cx:
        cx.execute(update(participants).where(participants.c.id == pid).values(**valeurs))


def noter(type_, participant_id=None, detail='', ip='', navigateur=''):
    with moteur().begin() as cx:
        cx.execute(insert(evenements).values(participant_id=participant_id, type=type_, detail=(detail or '')[:2000],
                                             ip=(ip or '')[:64], navigateur=(navigateur or '')[:300]))


def journal(limite=150):
    with moteur().connect() as cx:
        q = (select(evenements, participants.c.nom).select_from(evenements.outerjoin(participants))
             .order_by(evenements.c.le.desc(), evenements.c.id.desc()).limit(limite))
        return [dict(r._mapping) for r in cx.execute(q)]


def refus_par_participant():
    """Nombre de tentatives refusées (autre appareil, mauvais téléphone, code bloqué) par participant."""
    with moteur().connect() as cx:
        q = (select(evenements.c.participant_id, func.count()).where(evenements.c.type.like('refus_%'))
             .group_by(evenements.c.participant_id))
        return {pid: n for pid, n in cx.execute(q) if pid}


def lire_fichier(cle):
    with moteur().connect() as cx:
        r = cx.execute(select(fichiers.c.contenu).where(fichiers.c.cle == cle)).first()
        return bytes(r[0]) if r else None


def ecrire_fichier(cle, contenu):
    with moteur().begin() as cx:
        cx.execute(delete(fichiers).where(fichiers.c.cle == cle))
        if contenu:
            cx.execute(insert(fichiers).values(cle=cle, contenu=contenu))
