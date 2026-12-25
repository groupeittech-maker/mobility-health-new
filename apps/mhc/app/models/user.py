from sqlalchemy import Column, Integer, String, Boolean, Enum as SQLEnum, ForeignKey, Date, DateTime, Text
from sqlalchemy.orm import deferred, relationship
from sqlalchemy.types import TypeDecorator
from app.core.database import Base
from app.core.enums import Role
from app.models.base import TimestampMixin


class RoleColumn(TypeDecorator):
    """Enum role qui accepte les valeurs DB en majuscules ou minuscules (normalise en minuscules)."""
    impl = String(30)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if hasattr(value, "value"):
            return value.value
        return str(value).lower() if value else None

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        s = str(value).lower().strip()
        for r in Role:
            if r.value == s:
                return r
        return Role.USER


class User(Base, TimestampMixin):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=True)
    date_naissance = Column(Date, nullable=True)
    telephone = Column(String(20), nullable=True)
    numero_whatsapp = Column(String(20), nullable=True)  # WhatsApp si différent du téléphone
    sexe = Column(String(10), nullable=True)  # 'M', 'F', 'Autre'
    pays_residence = Column(String, nullable=True)
    nationalite = Column(String, nullable=True)
    numero_passeport = Column(String(50), nullable=True)
    validite_passeport = Column(Date, nullable=True)
    nom_contact_urgence = Column(String(100), nullable=True)
    contact_urgence = Column(String(30), nullable=True)
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    must_change_password = Column(Boolean, nullable=False, default=False, server_default="false")
    role = Column(RoleColumn, default=Role.USER, nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id", ondelete="SET NULL"), nullable=True, index=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="SET NULL"), nullable=True, index=True)
    # Rattachement à un réassureur (portail externe en consultation).
    reassureur_id = Column(Integer, ForeignKey("reassureurs.id", ondelete="SET NULL"), nullable=True, index=True)
    # Rattachement à un TPA (agents en lecture seule sur le réseau d'hôpitaux).
    tpa_id = Column(Integer, ForeignKey("tpas.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # Anciennement : validation médecin MH. Désormais l’activation se fait par e-mail (champs conservés pour l’historique / admin).
    email_verified = Column(Boolean, default=False, nullable=False)
    validation_inscription = Column(String(20), nullable=True, index=True)  # pending, approved, rejected
    validation_inscription_par = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    validation_inscription_date = Column(DateTime, nullable=True)
    validation_inscription_notes = Column(Text, nullable=True)
    # Informations médicales recueillies à l'inscription (pour validation par le médecin MH)
    maladies_chroniques = Column(Text, nullable=True)  # diabète, HTA, asthme, épilepsie, drépanocytose, cardiopathie, etc.
    traitements_en_cours = Column(Text, nullable=True)  # médicaments réguliers
    antecedents_recents = Column(Text, nullable=True)   # hospitalisation, chirurgie, suivi médical < 6 mois
    grossesse = Column(Boolean, nullable=True)         # si concernée (femme)
    # Photo de profil MyMHC (data URL base64), modifiable depuis le menu Compte.
    photo_profil = deferred(Column(Text, nullable=True))
    # Fraude avérée dans l'historique du client : refus automatique des souscriptions.
    fraude_signalee = Column(Boolean, default=False, nullable=False, server_default="false")
    fraude_motif = Column(Text, nullable=True)
    # Adresse physique : modifiable directement, sans validation MHC.
    adresse = Column(Text, nullable=True)
    # Acceptation des CGU + politique de confidentialité à l'inscription (trace légale).
    cgu_accepte_at = Column(DateTime, nullable=True)
    cgu_version = Column(String(20), nullable=True)
    # Sécurité (workflow V3 §3.2) : blocage après N échecs, session unique par appareil.
    failed_login_attempts = Column(Integer, default=0, nullable=False, server_default="0")
    locked_until = Column(DateTime, nullable=True)
    session_version = Column(Integer, default=0, nullable=False, server_default="0")
    last_device_id = Column(String(128), nullable=True)
    # Paramètres (§3.4) : langue de l'interface, langue des nouveaux documents, notifications.
    langue = Column(String(5), default="fr", nullable=False, server_default="fr")
    langue_documents = Column(String(5), default="fr", nullable=False, server_default="fr")
    notifications_non_essentielles = Column(Boolean, default=True, nullable=False, server_default="true")
    # Suppression de compte demandée par l'assuré : compte désactivé, données conservées.
    deleted_at = Column(DateTime, nullable=True)

    # Relations
    role_obj = relationship("RoleModel", back_populates="users", foreign_keys=[role_id])
    hospital = relationship("Hospital", back_populates="receptionists", foreign_keys=[hospital_id])
    tpa = relationship("Tpa", back_populates="agents", foreign_keys=[tpa_id])
    created_by = relationship("User", remote_side=[id], foreign_keys=[created_by_id], post_update=True)
    contacts_proches = relationship("ContactProche", back_populates="user", cascade="all, delete-orphan")
    projets_voyage = relationship("ProjetVoyage", back_populates="user", cascade="all, delete-orphan")
    souscriptions = relationship("Souscription", foreign_keys="Souscription.user_id", back_populates="user", cascade="all, delete-orphan")
    paiements = relationship("Paiement", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    prestations = relationship("Prestation", back_populates="user", cascade="all, delete-orphan")
    rapports = relationship("Rapport", foreign_keys="Rapport.user_id", back_populates="user", cascade="all, delete-orphan")
    rapports_signed = relationship("Rapport", foreign_keys="Rapport.signe_par", back_populates="signataire")
    invoices_validated_medical = relationship("Invoice", foreign_keys="Invoice.validation_medicale_par", back_populates="validateur_medical")
    invoices_validated_sinistre = relationship("Invoice", foreign_keys="Invoice.validation_sinistre_par", back_populates="validateur_sinistre")
    invoices_validated_compta = relationship("Invoice", foreign_keys="Invoice.validation_compta_par", back_populates="validateur_compta")
    medecin_referent_hospitals = relationship(
        "Hospital",
        back_populates="medecin_referent",
        foreign_keys="Hospital.medecin_referent_id"
    )
    medecin_conseil_destinations = relationship(
        "DestinationCountry",
        back_populates="medecin_conseil",
        foreign_keys="DestinationCountry.medecin_conseil_id",
    )
    hospital_stays_created = relationship(
        "HospitalStay",
        foreign_keys="HospitalStay.created_by_id",
        back_populates="created_by"
    )
    hospital_stays_assigned = relationship(
        "HospitalStay",
        foreign_keys="HospitalStay.assigned_doctor_id",
        back_populates="assigned_doctor"
    )
    hospital_stays_reported = relationship(
        "HospitalStay",
        foreign_keys="HospitalStay.report_submitted_by",
        back_populates="report_author"
    )
    assureurs_comptables = relationship(
        "Assureur",
        back_populates="agent_comptable",
        foreign_keys="Assureur.agent_comptable_id"
    )
    assureur_agents = relationship("AssureurAgent", back_populates="user", cascade="all, delete-orphan")
    courtier_agents = relationship("CourtierAgent", back_populates="user", cascade="all, delete-orphan")
    ekyc_sessions = relationship("EkycSession", back_populates="user")
    # Dernier jeton FCM enregistré par l’app mobile (un appareil ; remplacé à chaque enregistrement)
    fcm_registration_token = Column(Text, nullable=True)

