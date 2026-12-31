import logging
import os
from contextlib import contextmanager

import bcrypt
from dotenv import load_dotenv
from sqlalchemy import create_engine, event, exc, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker
import streamlit as st

logger = logging.getLogger(__name__)

load_dotenv(override=True)

DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("DB_URL")

if not DATABASE_URL:
    try:
        DATABASE_URL = st.secrets["DB_URL"]
    except Exception:
        DATABASE_URL = None

if not DATABASE_URL:
    DATABASE_URL = "postgresql://erp_user:Rahmatfh2026@127.0.0.1:5432/school_erp"

if "localhost" in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("localhost", "127.0.0.1")


def _get_tenant_context() -> tuple[int | None, bool]:
    """Récupère (school_id, is_super_admin) de manière défensive hors contexte UI si nécessaire."""
    try:
        state = st.session_state
    except Exception:
        return None, False

    is_super = bool(state.get("is_super_admin", False))
    raw_school_id = state.get("school_id")
    if raw_school_id is None or raw_school_id == "":
        return None, is_super
    try:
        sid = int(raw_school_id)
    except (TypeError, ValueError):
        return None, is_super
    return (sid if sid > 0 else None), is_super


if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        DATABASE_URL,
        connect_args={"timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()
else:
    engine = create_engine(
        DATABASE_URL,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 10},
    )

    @event.listens_for(engine, "checkout")
    def ping_connection(dbapi_connection, connection_record, connection_proxy):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SELECT 1")
        except Exception as err:
            raise exc.DisconnectionError() from err
        finally:
            cursor.close()


class TenantSession(Session):
    def query(self, *entities, **kwargs):
        query = super().query(*entities, **kwargs)
        school_id, is_super = _get_tenant_context()
        if school_id and not is_super:
            from database.models import User

            for entity in entities:
                if entity is User:
                    continue
                col = getattr(entity, "school_id", None)
                if col is not None:
                    query = query.filter(col == school_id)
        return query


@event.listens_for(Session, "after_begin")
def receive_after_begin(session, transaction, connection):
    if not DATABASE_URL or DATABASE_URL.startswith("sqlite"):
        return
    if connection.dialect.name != "postgresql":
        return

    school_id, is_super = _get_tenant_context()
    sid_value = "" if (is_super or not school_id) else str(school_id)

    try:
        connection.execute(
            text("SELECT set_config('app.current_school_id', :sid, true)"),
            {"sid": sid_value},
        )
    except Exception as err:
        logger.warning("Échec du paramétrage GUC app.current_school_id: %s", err)
        raise


SessionLocal = sessionmaker(
    class_=TenantSession,
    autocommit=False,
    autoflush=False,
    bind=engine,
)
Base = declarative_base()


@contextmanager
def get_db_session():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db():
    try:
        from database.models import (  # noqa: F401
            ActivityLog,
            Affectation,
            CahierTexte,
            Classe,
            Depense,
            EcheancePaiement,
            Eleve,
            EmploiDuTemps,
            Enseignant,
            Matiere,
            Note,
            Paiement,
            PlanificationEvaluation,
            Presence,
            Programme,
            School,
            SystemLog,
            User,
        )

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        Base.metadata.create_all(bind=engine)

        is_postgres = engine.dialect.name == "postgresql"
        bool_default = "FALSE" if is_postgres else "0"
        migrations = [
            f"ALTER TABLE users ADD COLUMN changer_mdp_requis BOOLEAN DEFAULT {bool_default};",
            "ALTER TABLE cahiers_texte ADD COLUMN duree FLOAT DEFAULT 1.0;",
            "ALTER TABLE users ADD COLUMN deleted_at TIMESTAMP;",
            "ALTER TABLE schools ADD COLUMN deleted_at TIMESTAMP;",
            "ALTER TABLE schools ADD COLUMN subdomain VARCHAR;",
            "ALTER TABLE classes ADD COLUMN deleted_at TIMESTAMP;",
            "ALTER TABLE eleves ADD COLUMN deleted_at TIMESTAMP;",
            "ALTER TABLE matieres ADD COLUMN volume_horaire FLOAT DEFAULT 0.0;",
        ]

        with engine.connect() as conn:
            for mig in migrations:
                try:
                    conn.execute(text(mig))
                    conn.commit()
                except Exception:
                    conn.rollback()

        with get_db_session() as db:
            ecole_defaut = db.query(School).first()
            if not ecole_defaut:
                ecole_defaut = School(
                    nom="Complexe Scolaire Privé Rahmat-FH",
                    code="CSP-RAHMAT",
                    devise="Excellence - Travail - Succès",
                    adresse="Niamey, Niger",
                    contacts="99797163",
                )
                db.add(ecole_defaut)
                db.flush()

            admin_user = db.query(User).filter(User.username == "admin").first()
            if not admin_user:
                default_hashed_pw = bcrypt.hashpw(
                    "admin2026".encode("utf-8"), bcrypt.gensalt()
                ).decode("utf-8")
                admin_user = User(
                    username="admin",
                    password=default_hashed_pw,
                    role="super_admin",
                    school_id=ecole_defaut.id,
                    changer_mdp_requis=True,
                )
                db.add(admin_user)

            admin_rahmat = (
                db.query(User).filter(User.username == "admin_rahmat").first()
            )
            if not admin_rahmat:
                default_hashed_pw = bcrypt.hashpw(
                    "admin2026".encode("utf-8"), bcrypt.gensalt()
                ).decode("utf-8")
                admin_rahmat = User(
                    username="admin_rahmat",
                    password=default_hashed_pw,
                    role="directeur",
                    school_id=ecole_defaut.id,
                    changer_mdp_requis=True,
                )
                db.add(admin_rahmat)

    except Exception as e:
        st.error(
            "❌ **Impossible de joindre la base de données via le tunnel SSH ou le serveur PostgreSQL.**\n\n"
            f"Détails techniques : `{e}`\n\n"
            "👉 *Veuillez vérifier que votre script de tunnel SSH est bien actif et que le port local est correct.*"
        )
        st.stop()