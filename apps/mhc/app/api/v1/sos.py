from typing import List, Optional
from datetime import datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, status, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy import func
from app.core.database import get_db, SessionLocal
from app.core.enums import Role, StatutWorkflowSinistre
from app.core.geo_coherence import alerte_geo_flags
from app.api.v1.auth import get_current_user
from app.models.user import User
from app.models.alerte import Alerte
from app.models.sinistre import Sinistre
from app.models.hospital import Hospital
from app.models.souscription import Souscription
from app.services.medecin_conseil import list_medecin_conseil_for_user
from app.models.attestation import Attestation
from app.models.questionnaire import Questionnaire
from app.models.notification import Notification
from app.models.prestation import Prestation
from app.models.hospital_stay import HospitalStay
from app.services.sinistre_attachment_service import attachment_to_info, get_certificat_deces_attachment
from app.schemas.alerte import AlerteCreate, AlerteResponse
from app.schemas.sinistre import (
    SinistreResponse,
    SinistreDetailResponse,
    HospitalInfo,
    PrestationInfo,
    SinistreWorkflowStepResponse,
    SinistreVerificationRequest,
)
from app.schemas.questionnaire import QuestionnaireResponse
from app.schemas.hospital_stay import HospitalStayResponse
from app.services.sinistre_workflow_service import ensure_workflow_steps, update_workflow_step
from app.services.referent_notification_reads import mark_notifications_read_for_relation
from app.services.referent_pipeline_service import (
    count_referent_pipeline_steps,
    get_referent_pipeline_step,
)
from pydantic import BaseModel
import uuid
import json
import asyncio
import logging
from typing import Dict, Set

router = APIRouter()
logger = logging.getLogger(__name__)

# Gestionnaire de connexions WebSocket
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[int, Set[WebSocket]] = {}  # user_id -> set of websockets
    
    async def connect(self, websocket: WebSocket, user_id: int):
        await websocket.accept()
        if user_id not in self.active_connections:
            self.active_connections[user_id] = set()
        self.active_connections[user_id].add(websocket)
    
    def disconnect(self, websocket: WebSocket, user_id: int):
        if user_id in self.active_connections:
            self.active_connections[user_id].discard(websocket)
            if not self.active_connections[user_id]:
                del self.active_connections[user_id]
    
    async def send_personal_message(self, message: dict, user_id: int):
        if user_id in self.active_connections:
            disconnected = set()
            for connection in self.active_connections[user_id]:
                try:
                    await connection.send_json(message)
                except:
                    disconnected.add(connection)
            # Nettoyer les connexions déconnectées
            for conn in disconnected:
                self.active_connections[user_id].discard(conn)
    
    async def broadcast_to_role(self, message: dict, role: Role):
        """Diffuser un message à tous les utilisateurs d'un rôle"""
        db = SessionLocal()
        try:
            users = db.query(User).filter(User.role == role, User.is_active == True).all()
            for user in users:
                await self.send_personal_message(message, user.id)
        finally:
            db.close()

manager = ConnectionManager()


def _enqueue_or_send_push_now(
    *,
    user_id: int,
    notification_id: int,
    channels: Optional[List[str]] = None,
) -> None:
    """
    Tente l'envoi asynchrone via Celery.
    En fallback (broker indisponible), exécute immédiatement la tâche en local.
    """
    from app.workers.tasks import send_notification_multi_channel

    payload_channels = channels or ["push"]
    try:
        send_notification_multi_channel.delay(
            user_id=user_id,
            notification_id=notification_id,
            channels=payload_channels,
        )
    except Exception as e:
        logger.warning(
            "Celery indisponible pour notif=%s user=%s, fallback sync: %s",
            notification_id,
            user_id,
            e,
        )
        try:
            send_notification_multi_channel.apply(
                kwargs={
                    "user_id": user_id,
                    "notification_id": notification_id,
                    "channels": payload_channels,
                }
            )
        except Exception:
            logger.exception(
                "Echec fallback push sync notif=%s user=%s",
                notification_id,
                user_id,
            )


def _normalize_photo_payload_to_url(photo_payload) -> Optional[str]:
    if not photo_payload:
        return None
    if isinstance(photo_payload, str):
        s = photo_payload.strip()
        if s.startswith("data:") or s.startswith("http://") or s.startswith("https://"):
            return s
        return None
    if isinstance(photo_payload, dict):
        url = (
            photo_payload.get("dataUrl")
            or photo_payload.get("url")
            or photo_payload.get("photo_url")
        )
        if url:
            return url
        b64 = photo_payload.get("base64")
        if b64:
            return f"data:image/jpeg;base64,{b64}"
    return None


def _photo_url_from_administratif_reponses(reponses: dict) -> Optional[str]:
    if not reponses or not isinstance(reponses, dict):
        return None
    personal = reponses.get("personal") or {}
    technical = reponses.get("technical") or {}
    photo_payload = (
        personal.get("photoIdentity")
        or personal.get("photo_identity")
        or technical.get("photoIdentity")
        or technical.get("photo_identity")
        or reponses.get("photoIdentity")
        or reponses.get("photo_identity")
        or reponses.get("identityPhoto")
        or reponses.get("identity_photo")
    )
    return _normalize_photo_payload_to_url(photo_payload)


def _subscription_identity_photo_url(db: Session, subscription_id: Optional[int]) -> Optional[str]:
    """Photo d'identité assuré (e-carte) depuis questionnaires admin / médical."""
    if not subscription_id:
        return None
    q_admin = (
        db.query(Questionnaire)
        .filter(
            Questionnaire.souscription_id == subscription_id,
            Questionnaire.type_questionnaire == "administratif",
        )
        .order_by(Questionnaire.version.desc())
        .first()
    )
    if q_admin and q_admin.reponses:
        url = _photo_url_from_administratif_reponses(q_admin.reponses)
        if url:
            return url
    q_med = get_latest_questionnaire(db, subscription_id, "medical")
    if q_med and q_med.reponses:
        from app.services.attestation_service import AttestationService

        payload = AttestationService._photo_payload_from_medical_dict(q_med.reponses)
        url = _normalize_photo_payload_to_url(payload)
        if url:
            return url
    return None


def _is_inline_image(value) -> bool:
    return isinstance(value, str) and value.startswith("data:image")


def _slim_questionnaire_reponses(reponses, drop_images: bool = False):
    """Allège les réponses d'un questionnaire : la même photo est souvent stockée
    en base64 sous plusieurs clés (photo_medicale / photoMedicale / photo_identity),
    ce qui triple le poids du dossier. On ne garde qu'un exemplaire, ou aucun si
    drop_images (vues liste)."""
    if not isinstance(reponses, dict):
        return reponses
    seen = set()
    slim = {}
    for key, value in reponses.items():
        if _is_inline_image(value):
            if drop_images or value in seen:
                continue
            seen.add(value)
        slim[key] = value
    return slim


def enrich_alerte_with_related_data(
    alerte: Alerte,
    sinistre: Optional[Sinistre] = None,
    hospital: Optional[Hospital] = None,
    db: Optional[Session] = None,
    include_photo: bool = True,
    include_geo: bool = False,
):
    """Injecter les métadonnées (sinistre/hôpital) dans l'objet Alerte.

    include_photo=False (listes) : pas de photo embarquée en base64 — plusieurs
    centaines de Ko par alerte, que les tableaux n'affichent pas."""
    if sinistre:
        setattr(alerte, "sinistre_id", sinistre.id)
    else:
        setattr(alerte, "sinistre_id", None)
    
    if hospital:
        setattr(alerte, "assigned_hospital", hospital)
        try:
            distance_km = calculate_distance(
                alerte.latitude,
                alerte.longitude,
                hospital.latitude,
                hospital.longitude,
            )
            setattr(alerte, "distance_to_hospital_km", round(float(distance_km), 2))
        except Exception:
            setattr(alerte, "distance_to_hospital_km", None)
    else:
        setattr(alerte, "assigned_hospital", None)
        setattr(alerte, "distance_to_hospital_km", None)
    
    if hasattr(alerte, "user") and alerte.user:
        setattr(alerte, "user_full_name", alerte.user.full_name or alerte.user.username)
        setattr(alerte, "user_email", alerte.user.email)
        setattr(alerte, "user_telephone", getattr(alerte.user, "telephone", None))
        user_photo = getattr(alerte.user, "photo_url", None)
        if not include_photo:
            if _is_inline_image(user_photo):
                user_photo = None
        elif not user_photo and db is not None:
            user_photo = _subscription_identity_photo_url(db, getattr(alerte, "souscription_id", None))
        setattr(alerte, "user_photo_url", user_photo)
        dn = getattr(alerte.user, "date_naissance", None)
        setattr(alerte, "user_date_naissance", dn.isoformat() if dn else None)
        setattr(alerte, "user_nom_contact_urgence", getattr(alerte.user, "nom_contact_urgence", None))
        setattr(alerte, "user_contact_urgence", getattr(alerte.user, "contact_urgence", None))
    else:
        setattr(alerte, "user_full_name", None)
        setattr(alerte, "user_email", None)
        setattr(alerte, "user_telephone", None)
        setattr(alerte, "user_photo_url", None)
        setattr(alerte, "user_date_naissance", None)
        setattr(alerte, "user_nom_contact_urgence", None)
        setattr(alerte, "user_contact_urgence", None)
    if hospital and getattr(hospital, "medecin_referent", None):
        med = hospital.medecin_referent
        setattr(alerte, "medecin_referent_nom", med.full_name or med.username or med.email)
        setattr(alerte, "medecin_referent_telephone", getattr(med, "telephone", None))
    else:
        setattr(alerte, "medecin_referent_nom", None)
        setattr(alerte, "medecin_referent_telephone", None)

    is_validated = False
    if sinistre:
        workflow_steps = getattr(sinistre, "workflow_steps", []) or []
        for step in workflow_steps:
            if step.step_key == "verification_urgence" and step.statut == StatutWorkflowSinistre.COMPLETED.value:
                is_validated = True
                break
    setattr(alerte, "is_validated", is_validated)

    is_oriented = bool(sinistre and getattr(sinistre, "hospital_stay", None) is not None)
    setattr(alerte, "is_oriented", is_oriented)

    # Cohérence GPS / destination déclarée (écran de traitement uniquement :
    # la résolution souscription → voyage → pays coûte 3 lazy-loads par alerte).
    if include_geo:
        souscription = getattr(alerte, "souscription", None)
        if souscription is None and db is not None and alerte.souscription_id:
            souscription = db.query(Souscription).filter(Souscription.id == alerte.souscription_id).first()
        flags = alerte_geo_flags(alerte, souscription)
        setattr(alerte, "destination_declaree", flags.get("destination"))
        setattr(alerte, "geo_coherence", flags.get("coherence"))
        setattr(alerte, "geo_distance_km", flags.get("distance_km"))
    else:
        setattr(alerte, "destination_declaree", None)
        setattr(alerte, "geo_coherence", None)
        setattr(alerte, "geo_distance_km", None)


def calculate_distance(lat1: Decimal, lon1: Decimal, lat2: Decimal, lon2: Decimal) -> float:
    """Calculer la distance en kilomètres entre deux points GPS (formule de Haversine)"""
    from math import radians, sin, cos, sqrt, atan2
    
    R = 6371  # Rayon de la Terre en km
    
    lat1_rad = radians(float(lat1))
    lat2_rad = radians(float(lat2))
    delta_lat = radians(float(lat2) - float(lat1))
    delta_lon = radians(float(lon2) - float(lon1))
    
    a = sin(delta_lat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(delta_lon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    
    return R * c


def _hospital_in_destination(db: Session, souscription: Souscription) -> Optional[Hospital]:
    """Établissement actif du pays de destination de la police (SOS sans géolocalisation)."""
    projet = getattr(souscription, "projet_voyage", None)
    pays = getattr(getattr(projet, "destination_country", None), "nom", None) if projet else None
    query = db.query(Hospital).filter(Hospital.est_actif == True)  # noqa: E712
    if pays:
        match = query.filter(func.lower(Hospital.pays) == pays.lower()).first()
        if match:
            return match
    return query.first()


def find_nearest_hospital(latitude: Decimal, longitude: Decimal, db: Session) -> Optional[Hospital]:
    """Trouver l'hôpital le plus proche"""
    hospitals = db.query(Hospital).filter(Hospital.est_actif == True).all()
    
    if not hospitals:
        return None
    
    nearest = None
    min_distance = float('inf')
    
    for hospital in hospitals:
        distance = calculate_distance(latitude, longitude, hospital.latitude, hospital.longitude)
        if distance < min_distance:
            min_distance = distance
            nearest = hospital
    
    return nearest


def user_has_hospital_access(user: User, sinistre: Optional[Sinistre], db: Session) -> bool:
    if not sinistre or not sinistre.hospital_id:
        return False
    if user.role in [Role.HOSPITAL_ADMIN, Role.AGENT_RECEPTION_HOPITAL, Role.MEDECIN_HOPITAL, Role.DOCTOR]:
        return bool(user.hospital_id and user.hospital_id == sinistre.hospital_id)
    if user.role == Role.MEDECIN_REFERENT_MH:
        if sinistre.medecin_referent_id and sinistre.medecin_referent_id == user.id:
            return True
        hospital = db.query(Hospital).filter(
            Hospital.id == sinistre.hospital_id,
            Hospital.medecin_referent_id == user.id
        ).first()
        return hospital is not None
    return False


def get_latest_questionnaire(
    db: Session,
    subscription_id: Optional[int],
    questionnaire_type: str = "medical"
) -> Optional[Questionnaire]:
    """Récupérer le questionnaire le plus récent d'une souscription pour un type donné."""
    if not subscription_id:
        return None
    
    return (
        db.query(Questionnaire)
        .filter(
            Questionnaire.souscription_id == subscription_id,
            Questionnaire.type_questionnaire == questionnaire_type,
            Questionnaire.statut != "archive"
        )
        .order_by(Questionnaire.version.desc(), Questionnaire.created_at.desc())
        .first()
    )


def _questionnaire_excerpt(questionnaire: Optional[Questionnaire]) -> Optional[str]:
    """Créer un extrait lisible du questionnaire pour les notifications."""
    if not questionnaire or not questionnaire.reponses:
        return None
    
    try:
        reponses = questionnaire.reponses
        if not isinstance(reponses, dict):
            return None
        
        lines = []
        
        # Maladies chroniques
        if reponses.get("chronicDiseases"):
            diseases = reponses["chronicDiseases"]
            if isinstance(diseases, list) and diseases:
                lines.append(f"• Maladies chroniques: {', '.join(diseases)}")
        
        # Traitements réguliers
        if reponses.get("regularTreatment") == "oui" and reponses.get("treatmentDetails"):
            lines.append(f"• Traitement en cours: {reponses['treatmentDetails']}")
        
        # Hospitalisations récentes
        if reponses.get("recentHospitalization") == "oui" and reponses.get("hospitalizationDetails"):
            lines.append(f"• Hospitalisation récente: {reponses['hospitalizationDetails']}")
        
        # Chirurgies récentes
        if reponses.get("recentSurgery") == "oui" and reponses.get("surgeryDetails"):
            lines.append(f"• Chirurgie récente: {reponses['surgeryDetails']}")
        
        # Symptômes
        if reponses.get("symptoms"):
            symptoms = reponses["symptoms"]
            if isinstance(symptoms, list) and symptoms:
                lines.append(f"• Symptômes: {', '.join(symptoms)}")
        
        # Maladies infectieuses
        if reponses.get("infectiousDiseases"):
            diseases = reponses["infectiousDiseases"]
            if isinstance(diseases, list) and diseases:
                lines.append(f"• Maladies infectieuses: {', '.join(diseases)}")
        
        # Sports à risque
        if reponses.get("riskySports"):
            sports = reponses["riskySports"]
            if isinstance(sports, list) and sports and sports[0] != "Aucun":
                lines.append(f"• Sports à risque: {', '.join(sports)}")
        
        # Équipement médical
        if reponses.get("medicalEquipment") == "oui" and reponses.get("equipmentDetails"):
            lines.append(f"• Équipement médical: {reponses['equipmentDetails']}")
        
        if not lines:
            return None
        
        result = "\n".join(lines)
        if len(result) > 500:
            return result[:500] + "..."
        return result
        
    except (TypeError, ValueError, KeyError) as e:
        return None


async def notify_hospital_reception(
    db: Session,
    sinistre: Sinistre,
    alerte: Alerte,
    hospital: Optional[Hospital],
    souscription: Optional[Souscription],
    assure: Optional[User],
    medical_questionnaire: Optional[Questionnaire] = None
):
    """Notifier la réception de l'hôpital assigné avec l'alerte et le dossier médical."""
    if not hospital:
        return
    
    recipients = db.query(User).filter(
        User.role == Role.AGENT_RECEPTION_HOPITAL,
        User.is_active == True,
        User.hospital_id == hospital.id
    ).all()

    if not recipients:
        recipients = db.query(User).filter(
            User.role == Role.AGENT_RECEPTION_HOPITAL,
            User.is_active == True,
            User.hospital_id.is_(None)
        ).all()
    
    if not souscription:
        souscription = db.query(Souscription).filter(
            Souscription.id == sinistre.souscription_id
        ).first()
    
    if not assure and souscription:
        assure = db.query(User).filter(User.id == souscription.user_id).first()
    
    assure_name = None
    if assure:
        assure_name = assure.full_name or assure.username or assure.email
    
    questionnaire_payload = None
    if medical_questionnaire:
        questionnaire_payload = {
            "id": medical_questionnaire.id,
            "type": medical_questionnaire.type_questionnaire,
            "version": medical_questionnaire.version,
            "statut": medical_questionnaire.statut,
            "reponses": medical_questionnaire.reponses,
            "updated_at": medical_questionnaire.updated_at.isoformat() if medical_questionnaire.updated_at else None,
        }
    
    hospital_payload = {
        "id": hospital.id,
        "nom": hospital.nom,
        "adresse": hospital.adresse,
        "ville": hospital.ville,
        "telephone": hospital.telephone,
        "email": hospital.email,
        "latitude": float(hospital.latitude) if hospital.latitude is not None else None,
        "longitude": float(hospital.longitude) if hospital.longitude is not None else None,
    }
    
    base_message = f"Alerte #{alerte.numero_alerte} assignée à {hospital.nom}.\n\n"
    base_message += f"📋 Informations:\n"
    base_message += f"• Priorité: {alerte.priorite.capitalize()}\n"
    base_message += f"• Adresse: {alerte.adresse or 'Non renseignée'}\n"
    if assure_name:
        base_message += f"• Assuré: {assure_name}\n"
    
    if medical_questionnaire:
        base_message += f"\n📄 Dossier médical #{medical_questionnaire.id} (version {medical_questionnaire.version}) disponible.\n"
    else:
        base_message += "\n⚠️ Aucun questionnaire médical n'est encore renseigné pour cet assuré.\n"
    
    for user in recipients:
        notification = Notification(
            user_id=user.id,
            type_notification="sos_alert_hospital",
            titre=f"Alerte SOS assignée à {hospital.nom}",
            message=base_message,
            lien_relation_id=sinistre.id,
            lien_relation_type="sinistre"
        )
        db.add(notification)
        db.flush()
        
        payload = {
            "type": "hospital_assignment",
            "alerte_id": alerte.id,
            "sinistre_id": sinistre.id,
            "numero_alerte": alerte.numero_alerte,
            "numero_sinistre": sinistre.numero_sinistre,
            "priorite": alerte.priorite,
            "description": alerte.description,
            "latitude": float(alerte.latitude) if alerte.latitude is not None else None,
            "longitude": float(alerte.longitude) if alerte.longitude is not None else None,
            "hospital": hospital_payload,
            "medical_questionnaire": questionnaire_payload,
        }
        await manager.send_personal_message(payload, user.id)
        
        _enqueue_or_send_push_now(
            user_id=user.id,
            notification_id=notification.id,
            channels=["push"],
        )


class MedecinConseilContactResponse(BaseModel):
    id: int
    nom: Optional[str] = None
    telephone: Optional[str] = None
    email: Optional[str] = None


class MedecinConseilAssignmentResponse(BaseModel):
    souscription_id: int
    numero_souscription: Optional[str] = None
    statut_souscription: Optional[str] = None
    destination: Optional[str] = None
    destination_country_id: Optional[int] = None
    destination_country_name: Optional[str] = None
    medecin_conseil: Optional[MedecinConseilContactResponse] = None


@router.get("/medecin-conseil", response_model=List[MedecinConseilAssignmentResponse])
async def get_medecin_conseil(
    souscription_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Coordonnées du médecin-conseil liées à la destination de souscription.
    Destiné à être mis en cache localement pour consultation hors ligne.
    """
    return list_medecin_conseil_for_user(
        db,
        current_user,
        souscription_id=souscription_id,
    )


def generate_numero_sinistre() -> str:
    """Générer un numéro de sinistre unique"""
    return f"SIN-{uuid.uuid4().hex[:8].upper()}-{datetime.utcnow().strftime('%Y%m%d')}"


# « resolue » = validée par le médecin-conseil : le parcours patient est en cours,
# l'assuré ne peut pas redéclencher un SOS tant que le dossier n'est pas clôturé.
ALERTE_STATUTS_ACTIFS = {"en_attente", "en_cours", "resolue"}


def _alerte_en_cours(db: Session, user_id: int) -> Optional[Alerte]:
    """Alerte SOS encore ouverte (en attente ou en cours) pour un assuré."""
    return (
        db.query(Alerte)
        .filter(Alerte.user_id == user_id, Alerte.statut.in_(ALERTE_STATUTS_ACTIFS))
        .order_by(Alerte.created_at.desc())
        .first()
    )


def _select_souscription_pour_sos(db: Session, user_id: int) -> Optional[Souscription]:
    """Choisit la souscription à utiliser pour un SOS.

    Ordre de préférence :
    1. couverture en cours (début passé, fin pas dépassée) avec attestation
       définitive valide ;
    2. couverture en cours sans attestation définitive ;
    3. n'importe quelle souscription active (la plus récente), pour que les
       contrôles suivants produisent le bon message (couverture pas commencée,
       attestation manquante…).

    À création égale, la plus récente d'abord.
    """
    actives = (
        db.query(Souscription)
        .filter(Souscription.user_id == user_id, Souscription.statut == "active")
        .order_by(Souscription.created_at.desc())
        .all()
    )
    if not actives:
        return None

    today = datetime.utcnow().date()
    attested_ids = {
        row[0]
        for row in db.query(Attestation.souscription_id)
        .filter(
            Attestation.souscription_id.in_([s.id for s in actives]),
            Attestation.type_attestation == "definitive",
            Attestation.est_valide == True,
        )
        .all()
    }

    def en_couverture(s: Souscription) -> bool:
        if s.date_debut and s.date_debut.date() > today:
            return False
        if s.date_fin and s.date_fin.date() < today:
            return False
        return True

    en_cours = [s for s in actives if en_couverture(s)]
    for s in en_cours:
        if s.id in attested_ids:
            return s
    if en_cours:
        return en_cours[0]
    return actives[0]


@router.post("/trigger", response_model=AlerteResponse, status_code=status.HTTP_201_CREATED)
async def trigger_sos(
    alerte_data: AlerteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Déclencher une alerte SOS.
    Crée une alerte, puis un sinistre, trouve l'hôpital le plus proche,
    et notifie les agents sinistre et médecins référents.
    """
    # Vérifier que l'utilisateur a une souscription active
    souscription = None
    if alerte_data.souscription_id:
        souscription = db.query(Souscription).filter(
            Souscription.id == alerte_data.souscription_id,
            Souscription.user_id == current_user.id,
            Souscription.statut == "active"
        ).first()
    else:
        # Chercher une souscription active pour l'utilisateur, en préférant
        # celles dont la couverture est en cours : la plus récente peut être
        # un renouvellement pas encore commencé, qui ne doit pas masquer une
        # police actuellement valable.
        souscription = _select_souscription_pour_sos(db, current_user.id)

    if not souscription:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Aucune souscription active trouvée pour cet utilisateur"
        )

    definitive_att = (
        db.query(Attestation)
        .filter(
            Attestation.souscription_id == souscription.id,
            Attestation.type_attestation == "definitive",
            Attestation.est_valide == True,
        )
        .first()
    )
    if not definitive_att:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Une attestation définitive est requise pour déclencher une alerte SOS (validation production en attente).",
        )
    if souscription.date_debut and souscription.date_debut.date() > datetime.utcnow().date():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Votre couverture n'a pas encore commencé (début le "
                f"{souscription.date_debut:%d/%m/%Y}) : les nouvelles demandes d'assistance sont bloquées jusque-là."
            ),
        )

    alerte_ouverte = _alerte_en_cours(db, current_user.id)
    if alerte_ouverte:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Une alerte SOS est déjà en cours pour cet assuré (#{alerte_ouverte.numero_alerte}). "
                "Patientez sa prise en charge ou contactez l'assistance avant d'en déclencher une autre."
            ),
        )

    # Générer un numéro d'alerte unique
    numero_alerte = f"ALERT-{uuid.uuid4().hex[:8].upper()}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    
    # Créer l'alerte
    alerte = Alerte(
        user_id=current_user.id,
        souscription_id=souscription.id,
        numero_alerte=numero_alerte,
        latitude=alerte_data.latitude,
        longitude=alerte_data.longitude,
        adresse=alerte_data.adresse,
        telephone_contact=alerte_data.telephone_contact,
        description=alerte_data.description,
        priorite=alerte_data.priorite,
        statut="en_attente"
    )
    
    db.add(alerte)
    db.commit()
    db.refresh(alerte)
    
    # Trouver l'hôpital le plus proche ; sans géolocalisation, un établissement
    # du pays de destination couvert par la police.
    if alerte_data.latitude is not None and alerte_data.longitude is not None:
        hospital = find_nearest_hospital(alerte_data.latitude, alerte_data.longitude, db)
    else:
        hospital = _hospital_in_destination(db, souscription)
    
    # Trouver un agent sinistre disponible (SOS_OPERATOR ou AGENT_SINISTRE_MH)
    agent_sinistre = db.query(User).filter(
        User.role.in_([Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH]),
        User.is_active == True
    ).first()
    
    # Trouver le médecin référent prioritaire lié à l'hôpital assigné.
    medecin_referent = None
    if hospital and getattr(hospital, "medecin_referent_id", None):
        medecin_referent = db.query(User).filter(
            User.id == hospital.medecin_referent_id,
            User.role == Role.MEDECIN_REFERENT_MH,
            User.is_active == True
        ).first()

    # Fallback de continuité : référent MH actif global.
    if not medecin_referent:
        medecin_referent = db.query(User).filter(
            User.role == Role.MEDECIN_REFERENT_MH,
            User.is_active == True
        ).first()

    # Dernier recours historique : doctor.
    if not medecin_referent:
        medecin_referent = db.query(User).filter(
            User.role == Role.DOCTOR,
            User.is_active == True
        ).first()
    
    # Créer le sinistre (numéro attribué lors de la validation médicale)
    sinistre = Sinistre(
        alerte_id=alerte.id,
        souscription_id=souscription.id,
        hospital_id=hospital.id if hospital else None,
        numero_sinistre=None,
        description=alerte_data.description,
        statut="en_cours",
        agent_sinistre_id=agent_sinistre.id if agent_sinistre else None,
        medecin_referent_id=medecin_referent.id if medecin_referent else None
    )
    
    db.add(sinistre)
    db.flush()
    
    # Mettre à jour le statut de l'alerte
    alerte.statut = "en_cours"
    
    # Créer des notifications pour l'agent sinistre et le médecin référent
    # puis déclencher les push APRÈS commit DB (sinon le worker peut ne pas voir la notification).
    pending_pushes: List[tuple[int, int]] = []
    numero_sinistre_placeholder = "attribué après validation médicale"

    if agent_sinistre:
        assure_name = current_user.full_name or current_user.username or current_user.email
        hospital_name = hospital.nom if hospital else "Non assigné"
        notification_agent = Notification(
            user_id=agent_sinistre.id,
            type_notification="sos_alert_received",
            titre="Nouvelle alerte SOS reçue",
            message=f"📋 Informations:\n• Alerte: #{numero_alerte}\n• Priorité: {alerte.priorite.capitalize()}\n• Assuré: {assure_name}\n• Hôpital assigné: {hospital_name}\n• Adresse: {alerte.adresse or 'Non renseignée'}",
            lien_relation_id=sinistre.id,
            lien_relation_type="sinistre"
        )
        db.add(notification_agent)
        db.flush()  # Pour obtenir l'ID de la notification
        
        pending_pushes.append((agent_sinistre.id, notification_agent.id))
    
    if medecin_referent:
        assure_name = current_user.full_name or current_user.username or current_user.email
        hospital_name = hospital.nom if hospital else "Non assigné"
        priorite_label = alerte.priorite.capitalize() if alerte.priorite else "Normale"
        adresse = alerte.adresse or "Non renseignée"
        description = alerte.description or "Aucune description fournie"
        
        # Message structuré et informatif
        message_medecin = (
            f"🚨 Alerte SOS déclenchée - Intervention médicale requise\n\n"
            f"📋 Informations:\n"
            f"• Alerte: #{numero_alerte}\n"
            f"• Priorité: {priorite_label}\n"
            f"• Assuré: {assure_name}\n"
            f"• Hôpital assigné: {hospital_name}\n"
            f"• Adresse: {adresse}\n"
            f"• Description: {description}\n"
            f"• Sinistre: {numero_sinistre_placeholder}"
        )
        
        notification_medecin = Notification(
            user_id=medecin_referent.id,
            type_notification="sos_alert",
            titre="Nouvelle alerte SOS - Intervention médicale requise",
            message=message_medecin,
            lien_relation_id=sinistre.id,
            lien_relation_type="sinistre"
        )
        db.add(notification_medecin)
        db.flush()
        
        # WebSocket médecin : après commit (voir plus bas) pour que GET /sos/{id} voie les données
        
        pending_pushes.append((medecin_referent.id, notification_medecin.id))

    medical_questionnaire = get_latest_questionnaire(db, souscription.id)
    await notify_hospital_reception(
        db=db,
        sinistre=sinistre,
        alerte=alerte,
        hospital=hospital,
        souscription=souscription,
        assure=current_user,
        medical_questionnaire=medical_questionnaire
    )
    
    ensure_workflow_steps(db, sinistre, alerte)

    alert_ws_payload = {
        "type": "new_alert",
        "alerte_id": alerte.id,
        "sinistre_id": sinistre.id,
        "numero_alerte": numero_alerte,
        "numero_sinistre": None,
        "latitude": float(alerte.latitude) if alerte.latitude is not None else None,
        "longitude": float(alerte.longitude) if alerte.longitude is not None else None,
        "adresse": alerte.adresse,
        "description": alerte.description,
        "priorite": alerte.priorite,
        "timestamp": datetime.utcnow().isoformat(),
    }

    db.commit()
    db.refresh(alerte)

    for push_user_id, push_notification_id in pending_pushes:
        _enqueue_or_send_push_now(
            user_id=push_user_id,
            notification_id=push_notification_id,
            channels=["push"],
        )

    # Après commit : les autres sessions (et le front qui fait GET /sos/{id}) voient l'alerte
    if medecin_referent:
        await manager.send_personal_message(
            {
                "type": "new_alert",
                "alerte_id": alerte.id,
                "sinistre_id": sinistre.id,
                "numero_alerte": numero_alerte,
                "numero_sinistre": None,
                "latitude": float(alerte.latitude) if alerte.latitude is not None else None,
                "longitude": float(alerte.longitude) if alerte.longitude is not None else None,
                "adresse": alerte.adresse,
                "description": alerte.description,
                "priorite": alerte.priorite,
                "timestamp": datetime.utcnow().isoformat(),
            },
            medecin_referent.id,
        )
    await manager.broadcast_to_role(alert_ws_payload, Role.SOS_OPERATOR)
    await manager.broadcast_to_role(alert_ws_payload, Role.AGENT_SINISTRE_MH)

    enrich_alerte_with_related_data(alerte, sinistre, hospital, db)
    
    return alerte


# Statuts considérés comme "clôturés" : à exclure de la liste "alertes en temps réel"
ALERTE_STATUTS_CLOTURES = {"annulee", "cloturee"}


def _build_alertes_query_for_user(db: Session, current_user: User):
    """Filtre alertes selon le rôle (identique à GET /sos/)."""
    query = db.query(Alerte).options(joinedload(Alerte.user))

    if current_user.role not in [Role.ADMIN, Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH, Role.DOCTOR]:
        hospital_ids: list[int] = []
        if current_user.role in [Role.HOSPITAL_ADMIN, Role.AGENT_RECEPTION_HOPITAL, Role.MEDECIN_HOPITAL]:
            if current_user.hospital_id:
                hospital_ids.append(current_user.hospital_id)
        if current_user.role == Role.MEDECIN_REFERENT_MH:
            med_hospitals = db.query(Hospital.id).filter(
                Hospital.medecin_referent_id == current_user.id
            ).all()
            hospital_ids.extend([row[0] for row in med_hospitals])
            if current_user.hospital_id:
                hospital_ids.append(current_user.hospital_id)
        hospital_ids = list(set([hid for hid in hospital_ids if hid]))

        if hospital_ids:
            query = query.join(Sinistre, Sinistre.alerte_id == Alerte.id).filter(
                Sinistre.hospital_id.in_(hospital_ids)
            )
        else:
            if current_user.role in [
                Role.HOSPITAL_ADMIN,
                Role.AGENT_RECEPTION_HOPITAL,
                Role.MEDECIN_REFERENT_MH,
                Role.MEDECIN_HOPITAL,
            ]:
                query = query.filter(False)
            else:
                query = query.filter(Alerte.user_id == current_user.id)
    return query


def _hydrate_alertes_for_response(db: Session, alertes: List[Alerte]) -> bool:
    """Enrichit les alertes (workflow, pipeline référent). Retourne True si commit requis."""
    if not alertes:
        return False

    alerte_ids = [alerte.id for alerte in alertes]
    sinistres = (
        db.query(Sinistre)
        .options(
            selectinload(Sinistre.workflow_steps),
            selectinload(Sinistre.hospital_stay).selectinload(HospitalStay.invoice),
        )
        .filter(Sinistre.alerte_id.in_(alerte_ids))
        .all()
    )
    sinistre_map = {sinistre.alerte_id: sinistre for sinistre in sinistres}

    hospital_ids = [sinistre.hospital_id for sinistre in sinistres if sinistre.hospital_id]
    hospital_map = {}
    if hospital_ids:
        hospitals = (
            db.query(Hospital)
            .options(joinedload(Hospital.medecin_referent))
            .filter(Hospital.id.in_(hospital_ids))
            .all()
        )
        hospital_map = {hospital.id: hospital for hospital in hospitals}

    souscription_ids = [a.souscription_id for a in alertes if a.souscription_id]
    souscription_map = {}
    if souscription_ids:
        souscriptions = db.query(Souscription).filter(Souscription.id.in_(souscription_ids)).all()
        souscription_map = {s.id: s.numero_souscription for s in souscriptions}

    workflow_modified_any = False
    for alerte in alertes:
        sinistre = sinistre_map.get(alerte.id)
        hospital = None
        if sinistre and sinistre.hospital_id:
            hospital = hospital_map.get(sinistre.hospital_id)
        enrich_alerte_with_related_data(alerte, sinistre, hospital, db, include_photo=False)
        setattr(
            alerte,
            "numero_souscription",
            souscription_map.get(alerte.souscription_id) if alerte.souscription_id else None,
        )
        steps = []
        if sinistre:
            steps_orm, wf_modified = ensure_workflow_steps(db, sinistre, alerte)
            if wf_modified:
                workflow_modified_any = True
            for s in sorted(steps_orm, key=lambda x: x.ordre):
                steps.append({
                    "step_key": s.step_key,
                    "titre": s.titre,
                    "ordre": s.ordre,
                    "statut": s.statut,
                    "completed_at": getattr(s, "completed_at", None),
                })
        setattr(alerte, "workflow_steps", steps)
        setattr(alerte, "referent_pipeline_step", get_referent_pipeline_step(alerte, sinistre))

    return workflow_modified_any


@router.get("/referent-pipeline/counts")
async def get_referent_pipeline_counts(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Compteurs pipeline médecin référent — source de vérité partagée web/mobile."""
    if current_user.role != Role.MEDECIN_REFERENT_MH and not getattr(current_user, "is_superuser", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé au médecin référent MH.",
        )

    query = _build_alertes_query_for_user(db, current_user)
    alertes = query.order_by(Alerte.created_at.desc()).limit(500).all()
    if not alertes:
        counts = count_referent_pipeline_steps([])
        counts["total"] = 0
        return counts

    if _hydrate_alertes_for_response(db, alertes):
        db.commit()

    steps = [getattr(a, "referent_pipeline_step", "sinistre") for a in alertes]
    counts = count_referent_pipeline_steps(steps)
    counts["total"] = len(alertes)
    return counts


# Profils habilités à voir les données médicales (motif/description) des
# alertes — les autres profils voient un verrou (RGPD / besoin d'en connaître).
MEDICAL_DATA_ROLES = {
    Role.ADMIN, Role.SOS_OPERATOR,
    Role.AGENT_SINISTRE_MH, Role.AGENT_SINISTRE_ASSUREUR,
    Role.AGENT_SINISTRE_COURTIER, Role.AGENT_CONFORMITE_SINISTRE,
    Role.MEDECIN_REFERENT_MH, Role.MEDECIN_HOPITAL,
    Role.AGENT_MEDICAL_MHC, Role.AGENT_MEDICAL_ASSUREUR,
    Role.AGENT_CONFORMITE_MEDICAL, Role.SUPERVISEUR_AFFAIRES_MEDICALES,
    Role.HOSPITAL_ADMIN, Role.AGENT_RECEPTION_HOPITAL,
}

MEDICAL_MASK = "🔒 Donnée réservée au pôle médical"


def can_see_medical_details(user: User) -> bool:
    return getattr(user, "role", None) in MEDICAL_DATA_ROLES


def _mask_medical_fields(alertes, user: User) -> None:
    """Masque la description (motif) pour les profils non médicaux/sinistre.
    À appeler APRÈS le commit d'hydratation (attribut transitoire, non persisté)."""
    if can_see_medical_details(user):
        return
    for a in alertes:
        # L'assuré voit toujours le motif de sa propre alerte.
        if a.user_id != user.id:
            a.description = MEDICAL_MASK


@router.get("", response_model=List[AlerteResponse])
@router.get("/", response_model=List[AlerteResponse])
async def get_alertes(
    skip: int = 0,
    limit: int = 50,
    statut: Optional[str] = None,
    realtime: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Obtenir la liste des alertes. Si realtime=true, exclut les alertes clôturées (resolue, annulee)."""
    skip = max(0, int(skip))
    raw_limit = max(1, int(limit))
    # Plafonds : la réception / l’hôpital et le front (sos-dashboard, hospital-reception) demandent souvent limit=200.
    if current_user.role in (Role.ADMIN, Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH):
        limit = min(raw_limit, 500)
    elif current_user.role in (
        Role.HOSPITAL_ADMIN,
        Role.AGENT_RECEPTION_HOPITAL,
        Role.MEDECIN_HOPITAL,
        Role.MEDECIN_REFERENT_MH,
    ):
        limit = min(raw_limit, 200)
    else:
        limit = min(raw_limit, 50)

    query = _build_alertes_query_for_user(db, current_user)

    if statut:
        query = query.filter(Alerte.statut == statut)
    if realtime:
        query = query.filter(Alerte.statut.notin_(ALERTE_STATUTS_CLOTURES))

    alertes = query.order_by(Alerte.created_at.desc()).offset(skip).limit(limit).all()

    if not alertes:
        return alertes

    try:
        if _hydrate_alertes_for_response(db, alertes):
            db.commit()
    except Exception:
        logger.exception("Hydratation des alertes échouée — retour des données brutes")
        db.rollback()

    _mask_medical_fields(alertes, current_user)
    return alertes


@router.get("/{alerte_id}", response_model=AlerteResponse)
async def get_alerte(
    alerte_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Obtenir une alerte par ID"""
    alerte = (
        db.query(Alerte)
        .options(joinedload(Alerte.user))
        .filter(Alerte.id == alerte_id)
        .first()
    )
    
    if not alerte:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alerte non trouvée"
        )
    
    sinistre = db.query(Sinistre).filter(Sinistre.alerte_id == alerte_id).first()
    allowed_roles = [Role.ADMIN, Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH, Role.DOCTOR, Role.MEDECIN_HOPITAL]
    if current_user.role not in allowed_roles:
        if alerte.user_id != current_user.id and not user_has_hospital_access(current_user, sinistre, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès non autorisé"
            )
    elif current_user.role in [Role.DOCTOR, Role.MEDECIN_HOPITAL]:
        if not user_has_hospital_access(current_user, sinistre, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès non autorisé à ce dossier"
            )
    hospital = None
    if sinistre and sinistre.hospital_id:
        hospital = (
            db.query(Hospital)
            .options(joinedload(Hospital.medecin_referent))
            .filter(Hospital.id == sinistre.hospital_id)
            .first()
        )
    enrich_alerte_with_related_data(alerte, sinistre, hospital, db, include_geo=True)
    if alerte.souscription_id:
        souscription = db.query(Souscription).filter(Souscription.id == alerte.souscription_id).first()
        if souscription:
            setattr(alerte, "numero_souscription", souscription.numero_souscription)
    else:
        setattr(alerte, "numero_souscription", None)

    steps: list = []
    workflow_modified = False
    if sinistre:
        steps_orm, workflow_modified = ensure_workflow_steps(db, sinistre, alerte)
        for s in sorted(steps_orm, key=lambda x: x.ordre):
            steps.append({
                "step_key": s.step_key,
                "titre": s.titre,
                "ordre": s.ordre,
                "statut": s.statut,
                "completed_at": getattr(s, "completed_at", None),
            })
    setattr(alerte, "workflow_steps", steps)
    if workflow_modified:
        db.commit()

    _mask_medical_fields([alerte], current_user)
    return alerte


@router.get("/{alerte_id}/sinistre", response_model=SinistreDetailResponse)
async def get_sinistre_by_alerte(
    alerte_id: int,
    light: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Obtenir les détails complets du sinistre associé à une alerte.

    light=true : sans les photos embarquées du questionnaire (vues liste)."""
    alerte = (
        db.query(Alerte)
        .options(joinedload(Alerte.user))
        .filter(Alerte.id == alerte_id)
        .first()
    )
    
    if not alerte:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alerte non trouvée"
        )
    
    # Récupérer le sinistre associé
    sinistre = (
        db.query(Sinistre)
        .options(
            selectinload(Sinistre.hospital_stay).selectinload(HospitalStay.assigned_doctor),
            selectinload(Sinistre.medecin_referent),
        )
        .filter(Sinistre.alerte_id == alerte_id)
        .first()
    )
    
    allowed_roles = [Role.ADMIN, Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH, Role.DOCTOR, Role.MEDECIN_HOPITAL]
    if current_user.role not in allowed_roles:
        if alerte.user_id != current_user.id and not user_has_hospital_access(current_user, sinistre, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès non autorisé"
            )
    elif current_user.role in [Role.DOCTOR, Role.MEDECIN_HOPITAL]:
        if not sinistre or not user_has_hospital_access(current_user, sinistre, db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès non autorisé à ce dossier"
            )
    
    if not sinistre:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sinistre non trouvé pour cette alerte"
        )
    
    # Récupérer l'hôpital si disponible
    hospital_info = None
    if sinistre.hospital_id:
        hospital = db.query(Hospital).filter(Hospital.id == sinistre.hospital_id).first()
        if hospital:
            hospital_info = HospitalInfo(
                id=hospital.id,
                nom=hospital.nom,
                adresse=hospital.adresse,
                ville=hospital.ville,
                pays=hospital.pays,
                telephone=hospital.telephone,
                email=hospital.email,
                latitude=hospital.latitude,
                longitude=hospital.longitude
            )
    
    # Récupérer les prestations (interventions)
    prestations = db.query(Prestation).filter(Prestation.sinistre_id == sinistre.id).all()
    prestations_info = [
        PrestationInfo(
            id=p.id,
            code_prestation=p.code_prestation,
            libelle=p.libelle,
            description=p.description,
            montant_unitaire=p.montant_unitaire,
            quantite=p.quantite,
            montant_total=p.montant_total,
            date_prestation=p.date_prestation,
            statut=p.statut
        )
        for p in prestations
    ]
    
    # Récupérer les noms des agents
    agent_sinistre_nom = None
    if sinistre.agent_sinistre_id:
        agent = db.query(User).filter(User.id == sinistre.agent_sinistre_id).first()
        if agent:
            agent_sinistre_nom = agent.full_name or agent.username or agent.email
    
    medecin_referent_nom = None
    if sinistre.medecin_referent_id:
        medecin = db.query(User).filter(User.id == sinistre.medecin_referent_id).first()
        if medecin:
            medecin_referent_nom = medecin.full_name or medecin.username or medecin.email

    workflow_steps, workflow_modified = ensure_workflow_steps(db, sinistre, alerte)
    if workflow_modified:
        db.commit()
        db.refresh(sinistre)
    else:
        db.flush()

    medical_questionnaire_payload = None
    if sinistre.souscription_id:
        latest_questionnaire = get_latest_questionnaire(db, sinistre.souscription_id)
        if latest_questionnaire:
            medical_questionnaire_payload = QuestionnaireResponse.model_validate(latest_questionnaire)
            medical_questionnaire_payload.reponses = _slim_questionnaire_reponses(
                medical_questionnaire_payload.reponses, drop_images=light
            )
    
    patient_info = None
    if hasattr(alerte, "user") and alerte.user:
        patient_info = {
            "id": alerte.user.id,
            "full_name": alerte.user.full_name or alerte.user.username,
            "email": alerte.user.email
        }

    hospital_stay_payload = None
    if sinistre.hospital_stay:
        hospital_stay_payload = HospitalStayResponse.model_validate(sinistre.hospital_stay)

    numero_souscription = None
    if sinistre.souscription_id:
        souscription = db.query(Souscription).filter(Souscription.id == sinistre.souscription_id).first()
        if souscription:
            numero_souscription = souscription.numero_souscription

    certificat_deces_attachment = get_certificat_deces_attachment(db, sinistre.id)
    certificat_deces_payload = (
        attachment_to_info(certificat_deces_attachment) if certificat_deces_attachment else None
    )

    return SinistreDetailResponse(
        id=sinistre.id,
        alerte_id=sinistre.alerte_id,
        souscription_id=sinistre.souscription_id,
        numero_souscription=numero_souscription,
        hospital_id=sinistre.hospital_id,
        numero_sinistre=sinistre.numero_sinistre,
        description=sinistre.description,
        statut=sinistre.statut,
        agent_sinistre_id=sinistre.agent_sinistre_id,
        medecin_referent_id=sinistre.medecin_referent_id,
        notes=sinistre.notes,
        created_at=sinistre.created_at,
        updated_at=sinistre.updated_at,
        hospital=hospital_info,
        prestations=prestations_info,
        agent_sinistre_nom=agent_sinistre_nom,
        medecin_referent_nom=medecin_referent_nom,
        workflow_steps=workflow_steps,
        medical_questionnaire=medical_questionnaire_payload,
        patient=patient_info,
        hospital_stay=hospital_stay_payload,
        certificat_deces=certificat_deces_payload,
    )


@router.post(
    "/sinistres/{sinistre_id}/verification",
    response_model=SinistreWorkflowStepResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_alert_veracity(
    sinistre_id: int,
    verification: SinistreVerificationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Permettre à un médecin référent de confirmer ou refuser la véracité d'une alerte.
    Cette action met à jour l'étape `verification_urgence` du workflow sinistre.
    """
    # Médecin-conseil, ou en relève l'agent médical / le superviseur des
    # affaires médicales MHC (étapes 2a/2b du workflow sinistre).
    allowed_roles = {
        Role.MEDECIN_REFERENT_MH,
        Role.AGENT_MEDICAL_MHC,
        Role.SUPERVISEUR_AFFAIRES_MEDICALES,
        Role.ADMIN,
    }
    if current_user.role not in allowed_roles and not getattr(current_user, "is_superuser", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé au médecin-conseil ou aux affaires médicales MHC."
        )

    sinistre = db.query(Sinistre).filter(Sinistre.id == sinistre_id).first()
    if not sinistre:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sinistre non trouvé"
        )

    alerte = db.query(Alerte).filter(Alerte.id == sinistre.alerte_id).first()

    if not user_has_hospital_access(current_user, sinistre, db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès non autorisé à ce sinistre"
        )

    target_status = (
        StatutWorkflowSinistre.COMPLETED if verification.approve else StatutWorkflowSinistre.CANCELLED
    )

    try:
        step = update_workflow_step(
            db=db,
            sinistre=sinistre,
            alerte=alerte,
            step_key="verification_urgence",
            statut=target_status,
            actor_id=current_user.id,
            notes=verification.notes,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Étape de vérification introuvable pour ce sinistre."
        )

    if verification.approve:
        if sinistre.statut == "annule":
            sinistre.statut = "en_cours"
        if alerte and alerte.statut not in {"cloturee"}:
            # Décision positive du médecin-conseil : l'alerte est validée — elle
            # reste visible en suivi jusqu'à la clôture du parcours (facturation).
            alerte.statut = "resolue"
        if not sinistre.numero_sinistre:
            from app.services.mhc_reference_service import allocate_sinistre_number
            if sinistre.souscription_id and sinistre.souscription is None:
                sinistre.souscription = db.query(Souscription).filter(
                    Souscription.id == sinistre.souscription_id
                ).first()
            if sinistre.hospital_id and sinistre.hospital is None:
                sinistre.hospital = db.query(Hospital).filter(Hospital.id == sinistre.hospital_id).first()
            sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        from app.services.mhc_care_document_service import issue_decision_documents
        try:
            issue_decision_documents(
                db,
                sinistre,
                approve=True,
                actor=current_user,
                notes=verification.notes,
                alerte=alerte,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

        # Étape 3 : l'accord n'émet aucun bon — on notifie l'agent d'accueil et
        # l'agent médical de la clinique pour l'acceptation du patient (bon 111).
        if sinistre.hospital_id:
            hospital = db.query(Hospital).filter(Hospital.id == sinistre.hospital_id).first()
            if hospital:
                recipients = db.query(User).filter(
                    User.role.in_([Role.AGENT_RECEPTION_HOPITAL, Role.MEDECIN_HOPITAL]),
                    User.is_active == True,  # noqa: E712
                    User.hospital_id == hospital.id
                ).all()

                alerte_label = alerte.numero_alerte if alerte else f"Alerte #{sinistre.alerte_id}"
                sinistre_label = sinistre.numero_sinistre or f"Sinistre #{sinistre.id}"

                for user in recipients:
                    notification = Notification(
                        user_id=user.id,
                        type_notification="alert_validated_by_referent",
                        titre="Accord de prise en charge",
                        message=f"Accord du médecin-conseil pour le sinistre {sinistre_label} (alerte {alerte_label}). Vous pouvez accepter le patient et émettre le bon 111.",
                        lien_relation_id=sinistre.id,
                        lien_relation_type="sinistre"
                    )
                    db.add(notification)
    else:
        sinistre.statut = "annule"
        if alerte:
            alerte.statut = "annulee"
        if not sinistre.numero_sinistre:
            from app.services.mhc_reference_service import allocate_sinistre_number
            if sinistre.souscription_id and sinistre.souscription is None:
                sinistre.souscription = db.query(Souscription).filter(
                    Souscription.id == sinistre.souscription_id
                ).first()
            if sinistre.hospital_id and sinistre.hospital is None:
                sinistre.hospital = db.query(Hospital).filter(Hospital.id == sinistre.hospital_id).first()
            sinistre.numero_sinistre = allocate_sinistre_number(db, sinistre)
        from app.services.mhc_care_document_service import issue_decision_documents
        try:
            issue_decision_documents(
                db,
                sinistre,
                approve=False,
                actor=current_user,
                notes=verification.notes,
                alerte=alerte,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    mark_notifications_read_for_relation(
        db,
        types=("sos_alert",),
        lien_relation_type="sinistre",
        lien_relation_id=sinistre.id,
    )

    db.commit()
    db.refresh(step)

    return step



# --- Déclaration manuelle (étape 1b) -----------------------------------------
# Le bénéficiaire appelle : le médecin-conseil, l'agent médical MHC ou le
# superviseur des affaires médicales recherche l'assuré puis déclenche le
# mécanisme d'alerte sinistre à sa place.

DECLARATION_MANUELLE_ROLES = {
    Role.MEDECIN_REFERENT_MH,
    Role.AGENT_MEDICAL_MHC,
    Role.SUPERVISEUR_AFFAIRES_MEDICALES,
    Role.ADMIN,
}


def _require_declaration_role(current_user: User) -> None:
    if current_user.role not in DECLARATION_MANUELLE_ROLES and not getattr(current_user, "is_superuser", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé au médecin-conseil ou aux affaires médicales MHC.",
        )


@router.get("/assures/search")
async def search_assures(
    q: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recherche d'un assuré (nom, e-mail ou téléphone) pour la déclaration manuelle."""
    _require_declaration_role(current_user)
    term = (q or "").strip()
    if len(term) < 2:
        return []
    like = f"%{term}%"
    users = (
        db.query(User)
        .filter(
            User.role == Role.USER,
            User.is_active == True,  # noqa: E712
            func.coalesce(User.full_name, "").ilike(like)
            | User.email.ilike(like)
            | func.coalesce(User.telephone, "").ilike(like),
        )
        .order_by(User.full_name)
        .limit(20)
        .all()
    )
    results = []
    for u in users:
        souscription = _select_souscription_pour_sos(db, u.id)
        results.append({
            "id": u.id,
            "nom": u.full_name or u.username or u.email,
            "email": u.email,
            "telephone": u.telephone,
            "souscription_active": {
                "id": souscription.id,
                "numero": souscription.numero_souscription,
                "date_debut": souscription.date_debut.strftime("%d/%m/%Y") if souscription.date_debut else None,
            } if souscription else None,
        })
    return results


class DeclarationManuelleRequest(BaseModel):
    user_id: int
    description: Optional[str] = None
    priorite: Optional[str] = "normale"
    hospital_id: Optional[int] = None
    adresse: Optional[str] = None
    telephone_contact: Optional[str] = None


@router.post("/declaration-manuelle", status_code=status.HTTP_201_CREATED)
async def declaration_manuelle(
    payload: DeclarationManuelleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Déclaration manuelle d'une alerte sinistre pour un assuré qui appelle.

    Crée le dossier (statut « Alerte reçue ») qui apparaît dans l'interface de
    réception des alertes — le circuit ensuite est le même qu'une alerte SOS.
    """
    _require_declaration_role(current_user)

    assure = db.query(User).filter(User.id == payload.user_id, User.role == Role.USER).first()
    if not assure:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assuré introuvable.")

    souscription = _select_souscription_pour_sos(db, assure.id)
    if not souscription:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Aucune souscription active pour cet assuré : la déclaration d'alerte nécessite une couverture en cours.",
        )
    if not (
        db.query(Attestation)
        .filter(
            Attestation.souscription_id == souscription.id,
            Attestation.type_attestation == "definitive",
            Attestation.est_valide == True,  # noqa: E712
        )
        .first()
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Une attestation définitive valide est requise pour déclarer une alerte pour cet assuré.",
        )
    # Même règle que POST /sos/trigger : pas de déclaration tant que la
    # couverture n'a pas débuté — le canal « médecin-conseil » ne contourne
    # pas le blocage appliqué à l'assuré.
    if souscription and souscription.date_debut and souscription.date_debut.date() > datetime.utcnow().date():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "La couverture de cet assuré n'a pas encore commencé (début le "
                f"{souscription.date_debut:%d/%m/%Y}) : la déclaration d'alerte est bloquée jusque-là."
            ),
        )

    alerte_ouverte = _alerte_en_cours(db, assure.id)
    if alerte_ouverte:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cet assuré a déjà une alerte SOS en cours (#{alerte_ouverte.numero_alerte}). "
                "Complétez ce dossier avant d'en ouvrir un autre."
            ),
        )

    numero_alerte = f"ALERT-{uuid.uuid4().hex[:8].upper()}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    description = payload.description or f"Déclaration manuelle par {current_user.full_name or current_user.email}"
    alerte = Alerte(
        user_id=assure.id,
        souscription_id=souscription.id if souscription else None,
        numero_alerte=numero_alerte,
        adresse=payload.adresse,
        telephone_contact=payload.telephone_contact,
        description=description,
        priorite=payload.priorite or "normale",
        statut="en_attente",
    )
    db.add(alerte)
    db.flush()

    hospital = None
    if payload.hospital_id:
        hospital = db.query(Hospital).filter(Hospital.id == payload.hospital_id, Hospital.est_actif == True).first()
        if not hospital:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Établissement introuvable.")

    sinistre = None
    if souscription:
        agent_sinistre = db.query(User).filter(
            User.role.in_([Role.SOS_OPERATOR, Role.AGENT_SINISTRE_MH]),
            User.is_active == True,  # noqa: E712
        ).first()
        medecin_referent = db.query(User).filter(
            User.id == hospital.medecin_referent_id,
            User.role == Role.MEDECIN_REFERENT_MH,
            User.is_active == True,  # noqa: E712
        ).first() if hospital and getattr(hospital, "medecin_referent_id", None) else None
        if not medecin_referent:
            medecin_referent = db.query(User).filter(
                User.role == Role.MEDECIN_REFERENT_MH,
                User.is_active == True,  # noqa: E712
            ).first()

        sinistre = Sinistre(
            alerte_id=alerte.id,
            souscription_id=souscription.id,
            hospital_id=hospital.id if hospital else None,
            numero_sinistre=None,
            description=description,
            statut="en_cours",
            agent_sinistre_id=agent_sinistre.id if agent_sinistre else None,
            medecin_referent_id=medecin_referent.id if medecin_referent else None,
        )
        db.add(sinistre)
        db.flush()
        alerte.statut = "en_cours"

        # Le médecin-conseil est destinataire de l'alerte (relève : affaires médicales).
        for u in db.query(User).filter(
            User.role.in_([
                Role.MEDECIN_REFERENT_MH,
                Role.AGENT_MEDICAL_MHC,
                Role.SUPERVISEUR_AFFAIRES_MEDICALES,
            ]),
            User.is_active == True,  # noqa: E712
        ).all():
            db.add(Notification(
                user_id=u.id,
                type_notification="sos_alert",
                titre="Alerte déclarée manuellement",
                message=f"Alerte {numero_alerte} déclarée par {current_user.full_name or current_user.email} pour {assure.full_name or assure.email}.",
                lien_relation_id=sinistre.id,
                lien_relation_type="sinistre",
            ))
        ensure_workflow_steps(db, sinistre, alerte)

    db.commit()
    return {
        "ok": True,
        "alerte_id": alerte.id,
        "numero_alerte": numero_alerte,
        "sinistre_id": sinistre.id if sinistre else None,
        "souscription_trouvee": souscription is not None,
    }
