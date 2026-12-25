"""Seed E2E prod — comptes et structures de test de bout en bout.

Exécuté dans le conteneur api :
  ssh root@srv1324425.hstgr.cloud "docker exec -i mobility_health_api python -" < scripts/_seed_e2e_prod.py

Crée (idempotent) :
- 1 TPA « TPA Assistance+ » + réseau CHUB (Congo) + Clinique Test Dakar (Sénégal)
- 3 agents TPA (sinistre / médical / comptable) — mdp TpaTest2026!
- Courtiers manquants : CI, CD, FR, BJ, GA (+ assureurs test si besoin)
- 1 bénéficiaire de test (CG) + dossier de démo complet au CHUB
  (alerte → sinistre → séjour → étape → bon → facture)
"""

from datetime import datetime

from app.core.database import SessionLocal
from app.core.enums import Role
from app.core.security import get_password_hash
from app.models.alerte import Alerte
from app.models.assureur import Assureur
from app.models.courtier import Courtier
from app.models.courtier_agent import CourtierAgent
from app.models.hospital import Hospital
from app.models.hospital_stay import HospitalStay
from app.models.invoice import Invoice
from app.models.mhc_care_document import MhcCareDocument
from app.models.sinistre import Sinistre
from app.models.sinistre_process_step import SinistreProcessStep
from app.models.tpa import Tpa
from app.models.user import User

db = SessionLocal()
created = []

PASSWORD = "TpaTest2026!"
BENEF_PASSWORD = "MhcTest2026!"


def get_or_create_user(email, role, tpa_id=None, **extra):
    u = db.query(User).filter(User.username == email).first()
    if u:
        if tpa_id and u.tpa_id != tpa_id:
            u.tpa_id = tpa_id
        return u, False
    u = User(
        email=email,
        username=email,
        hashed_password=get_password_hash(extra.pop("password", PASSWORD)),
        full_name=extra.pop("full_name", email.split("@")[0]),
        role=role,
        is_active=True,
        email_verified=True,
        must_change_password=False,
        is_superuser=False,
        tpa_id=tpa_id,
        **extra,
    )
    db.add(u)
    db.flush()
    return u, True


def get_or_create_assureur(nom, pays):
    a = db.query(Assureur).filter(Assureur.nom == nom).first()
    if not a:
        a = Assureur(nom=nom, pays=pays)
        db.add(a)
        db.flush()
        created.append(f"assureur:{nom}")
    return a


def get_or_create_courtier(nom, pays, assureur):
    from app.core.courtier_country import pays_key
    target = pays_key(pays)
    for c in db.query(Courtier).all():
        if pays_key(c.pays) == target:
            return c, False
    c = Courtier(nom=nom, pays=pays, assureur_id=assureur.id, commission_pct=25)
    db.add(c)
    db.flush()
    return c, True


# ---------------------------------------------------------------- TPA -------
tpa = db.query(Tpa).filter(Tpa.nom == "TPA Assistance+").first()
if not tpa:
    tpa = Tpa(nom="TPA Assistance+", pays="Congo", email="contact@tpa-assistance.test",
              telephone="+242060000001", contact_nom="Coordination TPA",
              notes="TPA de test E2E — réseau CHUB + Clinique Dakar")
    db.add(tpa)
    db.flush()
    created.append("tpa:TPA Assistance+")

for hosp_id in (1, 5):  # CHUB + Clinique Test Dakar
    h = db.query(Hospital).filter(Hospital.id == hosp_id).first()
    if h and h.tpa_id != tpa.id:
        h.tpa_id = tpa.id
        created.append(f"reseau:{h.nom}")

for uname, role, label in (
    ("tpa.sinistre@mhc-test.com", Role.AGENT_SINISTRE_TPA, "Agent Sinistre TPA"),
    ("tpa.medical@mhc-test.com", Role.AGENT_MEDICAL_TPA, "Agent Médical TPA"),
    ("tpa.compta@mhc-test.com", Role.AGENT_COMPTABLE_TPA, "Agent Comptable TPA"),
):
    u, isnew = get_or_create_user(uname, role, tpa_id=tpa.id, full_name=label)
    if isnew:
        created.append(f"agent:{uname}")

# ---------------------------------------------------- Courtiers manquants ---
wtw = db.query(Assureur).filter(Assureur.id == 1).first()  # wtw (Côte d'Ivoire)
specs = [
    ("Courtier Test Côte d'Ivoire", "Côte d'Ivoire", wtw),
    ("Courtier Test RDC", "RD Congo", get_or_create_assureur("Assureur Test RDC", "rd congo")),
    ("Courtier Test France", "France", get_or_create_assureur("Assureur Test France", "france")),
    ("Courtier Test Bénin", "Bénin", get_or_create_assureur("Assureur Test Bénin", "benin")),
    ("Courtier Test Gabon", "Gabon", get_or_create_assureur("Assureur Test Gabon", "gabon")),
]
for nom, pays, assureur in specs:
    c, isnew = get_or_create_courtier(nom, pays, assureur)
    if isnew:
        created.append(f"courtier:{nom}")

# Rattacher les agents courtier libres (comptes matrice sans liaison) à MM3
mm3 = db.query(Courtier).filter(Courtier.nom == "MM3").first()
if mm3:
    for uname, type_agent in (
        ("prod.courtier2@mhc-test.com", "production"),
    ):
        pass  # pas d'agent libre connu — voir section suivante

# Agents courtier de la matrice existante non rattachés → MM3
existing = {r[0] for r in db.query(CourtierAgent.user_id).all()}
for uname, type_agent in (
    ("prod.courtier@gmail.com", "production"),
    ("sinistre.courtier@gmail.com", "sinistre"),
):
    u = db.query(User).filter(User.username == uname).first()
    if u and u.id not in existing:
        db.add(CourtierAgent(courtier_id=mm3.id, user_id=u.id, type_agent=type_agent))
        created.append(f"liaison:{uname}->MM3:{type_agent}")

# ------------------------------------------------ Bénéficiaire + dossier ----
benef, isnew = get_or_create_user(
    "beneficiaire.test@mhc-test.com", Role.USER,
    full_name="Bénéficiaire Test", pays_residence="CG",
    password=BENEF_PASSWORD,
)
if isnew:
    created.append("beneficiaire.test")

sin = db.query(Sinistre).filter(Sinistre.numero_sinistre == "SIN-TPA-DEMO-001").first()
if not sin:
    alerte = Alerte(
        user_id=benef.id,
        numero_alerte="AL-TPA-DEMO-001",
        statut="en_cours",
        priorite="elevee",
        description="Douleurs abdominales aiguës — démonstration E2E",
        adresse="Brazzaville, Centre-ville",
        telephone_contact="+242060000002",
    )
    db.add(alerte)
    db.flush()
    sin = Sinistre(
        alerte_id=alerte.id,
        hospital_id=1,
        numero_sinistre="SIN-TPA-DEMO-001",
        statut="en_cours",
        description="Dossier de démonstration TPA — circuit complet",
    )
    db.add(sin)
    db.flush()
    stay = HospitalStay(
        sinistre_id=sin.id, hospital_id=1, patient_id=benef.id,
        status="in_progress", report_status="draft",
        service_concerne="Urgences", chambre="B12",
    )
    db.add(stay)
    db.flush()
    for ordre, key, titre, statut in (
        (1, "alerte_recue", "Alerte reçue", "done"),
        (2, "prise_en_charge", "Prise en charge accordée", "done"),
        (3, "hospitalisation", "Hospitalisation en cours", "in_progress"),
        (4, "facturation", "Facturation", "pending"),
    ):
        db.add(SinistreProcessStep(
            sinistre_id=sin.id, step_key=key, titre=titre, ordre=ordre, statut=statut,
            completed_at=datetime.utcnow() if statut == "done" else None,
        ))
    db.add(MhcCareDocument(
        sinistre_id=sin.id, document_type="bh", numero="BH-TPA-DEMO-001",
        statut="emi", issued_at=datetime.utcnow(), issued_by_id=benef.id,
        payload={"hopital": "CHUB", "motif": "Observation chirurgicale"},
    ))
    db.add(Invoice(
        hospital_id=1, hospital_stay_id=stay.id,
        numero_facture="FAC-TPA-DEMO-001",
        montant_ht=450000, montant_tva=81000, montant_ttc=531000,
        date_facture=datetime.utcnow(), statut="pending_sinistre",
        validation_medicale="approved",
    ))
    created.append("dossier:SIN-TPA-DEMO-001")

db.commit()
db.close()
print("SEED OK")
for c in created:
    print(" +", c)
print("Total:", len(created), "éléments créés")
