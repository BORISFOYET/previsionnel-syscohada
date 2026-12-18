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

# ---------- réseaux sociaux ----------
RESEAUX = [('tiktok', 'TikTok'), ('instagram', 'Instagram'), ('facebook', 'Facebook'), ('youtube', 'YouTube'),
           ('linkedin', 'LinkedIn')]
FORMATS = [('short', 'Short / Reel 9:16'), ('video', 'Vidéo longue'), ('carrousel', 'Carrousel'), ('image', 'Image'),
           ('story', 'Story'), ('texte', 'Post texte / article'), ('live', 'Live')]
STATUTS_PUB = [('a_preparer', 'À préparer'), ('prete', 'Prête'), ('programmee', 'Programmée'),
               ('publiee', 'Publiée'), ('annulee', 'Annulée')]
# Heures de publication proposées (heure de Douala), à ajuster selon les statistiques de chaque compte.
HEURES = {'tiktok': '19:00', 'instagram': '19:30', 'facebook': '20:00', 'youtube': '18:00', 'linkedin': '08:30'}
COMPTES_DEFAUT = [
    ('tiktok', "ACCOUNT'S CONSEIL", '@accounts.conseil', 'https://www.tiktok.com/@accounts.conseil'),
    ('instagram', "ACCOUNT'S CONSEIL | PME Afrique", '@accounts.conseil', 'https://www.instagram.com/accounts.conseil'),
    ('facebook', "Account's", 'MyAccountsagency', 'https://www.facebook.com/MyAccountsagency'),
    ('youtube', "ACCOUNT'S CONSEIL", '@ACCOUNTS.CONSEIL', 'https://www.youtube.com/@ACCOUNTS.CONSEIL'),
    ('linkedin', "ACCOUNT'S CONSEIL", 'account-s-conseil', 'https://www.linkedin.com/company/account-s-conseil'),
]
HASHTAGS = {
    'tiktok': '#entrepreneur #businessplan #afrique #pme #argent #conseil',
    'instagram': '#entrepreneuriat #businessplan #afriquefrancophone #pme #gestion #accountsconseil',
    'facebook': '#entrepreneuriat #businessplan #Afrique #PME',
    'youtube': '#shorts #entrepreneur #businessplan #afrique',
    'linkedin': '#PME #Afrique #BusinessPlan #Entrepreneuriat #OHADA',
}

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


publications = Table('publications', meta,
                     Column('id', Integer, primary_key=True),
                     Column('reseau', String(20), nullable=False, index=True),
                     Column('format', String(20), nullable=False, default='short'),
                     Column('date_publication', Date, nullable=False, index=True),
                     Column('heure', String(5), default=''),
                     Column('video_id', Integer, index=True),
                     Column('titre', String(200), nullable=False),
                     Column('legende', Text, default=''),
                     Column('hashtags', Text, default=''),
                     Column('statut', String(20), default='a_preparer', nullable=False),
                     Column('lien', String(300), default=''),
                     Column('vues', Integer),
                     Column('likes', Integer),
                     Column('commentaires', Integer),
                     Column('partages', Integer),
                     Column('abonnes_gagnes', Integer),
                     Column('notes', Text, default=''),
                     Column('maj_par', String(80), default=''),
                     Column('maj_le', DateTime, server_default=func.now()))

comptes = Table('comptes', meta,
                Column('reseau', String(20), primary_key=True),
                Column('nom', String(120), default=''),
                Column('identifiant', String(120), default=''),
                Column('url', String(300), default=''),
                Column('abonnes', Integer),
                Column('abonnes_le', Date),
                Column('maj_par', String(80), default=''))

releves = Table('releves_abonnes', meta,
                Column('id', Integer, primary_key=True),
                Column('reseau', String(20), nullable=False, index=True),
                Column('date', Date, nullable=False),
                Column('abonnes', Integer, nullable=False),
                Column('maj_par', String(80), default=''))


def publications_pour_video(v):
    """Le même short part sur TikTok, Instagram, Facebook et YouTube ; les vidéos Formation partent aussi sur LinkedIn."""
    hook = (v.get('hook') or '').split('\n')[0].strip()
    cta = (v.get('cta') or '').split('\n')[0].strip()
    reseaux = ['tiktok', 'instagram', 'facebook', 'youtube'] + (['linkedin'] if v.get('categorie') == 'formation' else [])
    statut = 'publiee' if v.get('statut') == 'publie' else 'a_preparer'
    lignes = []
    for r in reseaux:
        legende = hook if r != 'linkedin' else f"{v.get('titre', '')}\n\n{hook}"
        if cta:
            legende += '\n\n' + cta
        lignes.append({'reseau': r, 'format': 'short', 'date_publication': v['date_publication'], 'heure': HEURES[r],
                       'video_id': v['id'], 'titre': v.get('titre') or 'Sans titre', 'legende': legende,
                       'hashtags': HASHTAGS[r], 'statut': statut, 'lien': '', 'notes': '', 'maj_par': 'Claude'})
    return lignes


def _seed_reseaux(cx):
    if cx.execute(select(func.count()).select_from(comptes)).scalar() == 0:
        cx.execute(comptes.insert(), [{'reseau': r, 'nom': n, 'identifiant': i, 'url': u, 'maj_par': 'Claude'}
                                      for r, n, i, u in COMPTES_DEFAUT])
    if cx.execute(select(func.count()).select_from(publications)).scalar() == 0:
        lignes = []
        for v in cx.execute(select(videos).order_by(videos.c.date_publication, videos.c.id)):
            lignes += publications_pour_video(dict(v._mapping))
        if lignes:
            cx.execute(publications.insert(), lignes)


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
            _seed_reseaux(cx)
            if _moteur.dialect.name == 'postgresql':
                from sqlalchemy import text
                for t in (videos, publications, comptes, releves):
                    cx.execute(text(f'alter table {t.fullname} enable row level security'))
    return _moteur


def reinitialiser(url=None):
    global _moteur
    if url:
        os.environ['DATABASE_URL'] = url
    _moteur = None
    return moteur()
