"""Seed local E2E (SQLite mobility_health_bo.db) — comptes de démo + données
métier minimales pour les tests Playwright du back-office.
Usage: python scripts/_seed_e2e_local.py (avec les mêmes variables d'env que uvicorn)
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import engine, Base, SessionLocal
import app.main  # noqa: F401 — importe tous les modèles

from app.core.security import get_password_hash
from app.models.user import User
from app.models.hospital import Hospital
from app.models.assureur import Assureur
from app.models.courtier import Courtier
from app.models.reassureur import Reassureur
from app.models.alerte import Alerte
from app.models.sinistre import Sinistre

Base.metadata.create_all(bind=engine)
db = SessionLocal()
now = datetime.utcnow()

DEMO = "$2b$12$Jvi7/pJsrGdNqYQERf6Wpuw9J65woDs/39hhPEpA/BNK0ZotUfngO"  # mh@123


def ensure(model, defaults=None, **lookup):
    obj = db.query(model).filter_by(**lookup).first()
    if obj:
        return obj
    obj = model(**lookup, **(defaults or {}))
    db.add(obj)
    db.flush()
    return obj


# --- Structures ---
hospital = ensure(Hospital, id=1, defaults={
    "nom": "CHU Treichville", "pays": "Côte d'Ivoire", "ville": "Abidjan",
    "latitude": 5.3166, "longitude": -4.0333, "est_actif": True,
})
assureur = ensure(Assureur, id=1, defaults={"nom": "NSIA Assurance", "pays": "Côte d'Ivoire"})
courtier = ensure(Courtier, id=1, defaults={
    "nom": "Cabinet Koffi & Associés", "pays": "Côte d'Ivoire",
    "commission_pct": 10, "assureur_id": 1,
})
reassureur = ensure(Reassureur, id=1, defaults={
    "nom": "Africa Re", "pays": "Nigeria", "est_actif": True,
})


def ensure_user(username, email, password_hash, role, **extra):
    u = db.query(User).filter_by(username=username).first()
    if u:
        return u
    u = User(
        username=username, email=email, hashed_password=password_hash,
        full_name=extra.pop("full_name", username), role=role,
        is_active=True, email_verified=True, created_at=now, updated_at=now,
        **extra,
    )
    db.add(u)
    db.flush()
    return u


admin = ensure_user("admin", "admin@mobilityhealth.com",
                    "$2b$12$Gqz5l9D7fpD6sc0AaXImsemJFOnW0Glb0VIu20AylimyT/JRlm8Bi",  # admin123
                    "admin", full_name="Administrateur", is_superuser=True)
ensure_user("sup.technique", "sup.technique@mhc.demo", DEMO, "superviseur_technique", full_name="Superviseur Technique")
ensure_user("verif.reassureur", "verif.reassureur@mhc.demo", DEMO, "agent_verificateur_reassureur",
            full_name="Vérificateur Africa Re", reassureur_id=1)
ensure_user("reception.hopital", "reception.hopital@mhc.demo", DEMO, "agent_reception_hopital",
            full_name="Agent Réception CHU", hospital_id=1)
ensure_user("medecin.hopital", "medecin.hopital@mhc.demo", DEMO, "medecin_hopital",
            full_name="Dr. Traoré CHU", hospital_id=1)
medecin_conseil = ensure_user("medecin.conseil", "medecin.conseil@mhc.demo", DEMO, "medecin_referent_mh",
            full_name="Dr. Kouadio Médecin-Conseil")
ensure_user("agent.medical", "agent.medical@mhc.demo", DEMO, "agent_medical_mhc",
            full_name="Agent Médical MHC")
ensure_user("sos_operator", "sos@mobilityhealth.com",
            "$2b$12$5RcDqkywXTdDP1BiaSE11uR8wvfrucFgHwAGj/Od8WdQpIMZIL1pq",  # sos123
            "sos_operator", full_name="Opérateur SOS")
assure = ensure_user("user", "user@mobilityhealth.com",
                     "$2b$12$dXAnThajWMXGDuqQZ9CqiuCqWWQpGEiJLpToU7AVFZHy8Qgx4kZiS",  # user123
                     "user", full_name="Aya Koné")

# --- Données métier : alerte + sinistre rattachés au CHU (id 1) ---
alerte = db.query(Alerte).filter_by(numero_alerte="ALT-E2E-001").first()
if not alerte:
    alerte = Alerte(
        user_id=assure.id,
        numero_alerte="ALT-E2E-001",
        latitude=5.32, longitude=-4.02,
        description="Douleur thoracique intense",
        statut="en_cours", priorite="haute",
    )
    db.add(alerte)
    db.flush()

sinistre = db.query(Sinistre).filter_by(numero_sinistre="SIN-E2E-001").first()
if not sinistre:
    sinistre = Sinistre(
        alerte_id=alerte.id,
        hospital_id=1,
        numero_sinistre="SIN-E2E-001",
        statut="en_cours",
        decision_mc="accord",
        description="Douleur thoracique",
        created_at=now, updated_at=now,
    )
    db.add(sinistre)
    db.flush()

# Le médecin-conseil du dossier — requis pour valider le rapport de séjour.
sinistre.medecin_referent_id = medecin_conseil.id

db.commit()
print("Seed OK :", db.query(User).count(), "users,",
      db.query(Alerte).count(), "alertes,",
      db.query(Sinistre).count(), "sinistres")
