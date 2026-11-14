"""Bootstrap dell'accesso database con SQLAlchemy."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fluxura.config import settings

# Engine condiviso con ``pool_pre_ping`` per verificare connessioni stale.
engine = create_engine(settings.database_url, pool_pre_ping=True)

# La factory viene iniettata nei repository e apre sessioni indipendenti per task/worker.
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
