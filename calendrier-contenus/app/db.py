"""Base de données du calendrier de contenus.

Production : PostgreSQL (Supabase) via DATABASE_URL, tables dans le schéma DB_SCHEMA (par défaut aucun).
Local et tests : SQLite.
Au premier démarrage, la table est remplie avec app/data/seed.json (les scripts rédigés).
"""
import datetime as dt
import json
import os
from pathlib import Path

from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Table, Text, create_engine, func, select

SCHEMA = os.environ.get('DB_SCHEMA') or None
meta = MetaData(schema=SCHEMA)

STATUTS = [('a_tourner', 'À tourner'), ('tourne', 'Tournée'), ('monte', 'Montée'), ('publie', 'Publiée')]
CATEGORIES = [('formation', 'Formation'), ('entrepreneurs', 'Entrepreneurs')]
PRODUITS = [('', 'Aucun (appel à l\'action communautaire)'), ('previsionnel', 'Prévisionnel en ligne'),
            ('kit', 'Kit de gestion TPE'), ('seminaire', 'Séminaire business plan')]
CHAMPS_SCRIPT = ['hook', 'presentation', 'probleme', 'solution', 'cta', 'ecran']

videos = Table('videos', meta,
               Column('id', Integer, primary_key=True),
               Column('date_publication', Date, nullable=False, index=True),
               Column('date_tournage', Date),
               Column('categorie', String(20), nullable=False),
               Column('titre', String(200), nullable=False),
               Column('pays', String(80), default=''),
               Column('lieu', String(160), default=''),
               Column('produit', String(20), default=''),
               Column('hook', Text, default=''),
               Column('presentation', Text, default=''),
               Column('probleme', Text, default=''),
               Column('solution', Text, default=''),
               Column('cta', Text, default=''),
               Column('ecran', Text, default=''),
               Column('statut', String(20), default='a_tourner', nullable=False),
               Column('notes', Text, default=''),
               Column('lien', String(300), default=''),
               Column('maj_par', String(80), default=''),
               Column('maj_le', DateTime, server_default=func.now()))


def _url():
    url = os.environ.get('DATABASE_URL', 'sqlite:///contenus.db')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    if url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url


def date_tournage_par_defaut(pub: dt.date) -> dt.date:
    """Tournage le mardi (pour lun-mar-mer de la semaine suivante) et le jeudi (pour jeu-ven)."""
    if pub <= dt.date(2026, 12, 16):
        return dt.date(2026, 12, 8)  # premier tournage : 6 vidéos d'un coup
    lundi_prec = pub - dt.timedelta(days=pub.weekday() + 7)
    return lundi_prec + dt.timedelta(days=1 if pub.weekday() <= 2 else 3)


def _seed(cx):
    data = json.loads((Path(__file__).parent / 'data' / 'seed.json').read_text(encoding='utf-8'))
    lignes = []
    for v in data:
        pub = dt.date.fromisoformat(v['date'])
        lignes.append({'date_publication': pub, 'date_tournage': date_tournage_par_defaut(pub),
                       'categorie': v['categorie'], 'titre': v['titre'], 'pays': v['pays'], 'lieu': v['lieu'],
                       'produit': v['produit'], 'statut': 'a_tourner', 'notes': '', 'lien': '', 'maj_par': 'Claude',
                       **{k: v[k] for k in CHAMPS_SCRIPT}})
    cx.execute(videos.insert(), lignes)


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
        with _moteur.begin() as cx:
            if _moteur.dialect.name == 'postgresql':
                from sqlalchemy import text
                cx.execute(text('select pg_advisory_xact_lock(7240512)'))  # un seul remplissage initial
            if cx.execute(select(func.count()).select_from(videos)).scalar() == 0:
                _seed(cx)
            if _moteur.dialect.name == 'postgresql':
                from sqlalchemy import text
                cx.execute(text(f'alter table {videos.fullname} enable row level security'))
    return _moteur


def reinitialiser(url=None):
    global _moteur
    if url:
        os.environ['DATABASE_URL'] = url
    _moteur = None
    return moteur()
