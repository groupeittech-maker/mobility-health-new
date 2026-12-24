"""Tests unitaires du moteur de décision automatique des souscriptions."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.enums import StatutSouscription
from app.services.subscription_decision_service import SubscriptionDecisionEngine


def _user(age: int | None = 35):
    birthdate = date(1990, 1, 1) if age is None else date(datetime.now().year - age, 1, 1)
    return SimpleNamespace(
        id=1,
        date_naissance=birthdate,
        full_name="Test User",
        email="test@example.com",
    )


def _product(
    age_min: int | None = 18,
    age_max: int | None = 69,
    duree_max: int | None = 365,
    zones: dict | None = None,
):
    return SimpleNamespace(
        id=1,
        age_minimum=age_min,
        age_maximum=age_max,
        duree_max_jours=duree_max,
        zones_geographiques=zones or {},
    )


def _project(destination: str = "France", days: int = 10, participants: int = 1):
    return SimpleNamespace(
        id=1,
        destination=destination,
        date_depart=datetime(2026, 10, 1),
        date_retour=datetime(2026, 10, 1) + __import__("datetime").timedelta(days=days),
        nombre_participants=participants,
    )


def _subscription():
    return SimpleNamespace(
        id=1,
        statut=StatutSouscription.EN_ATTENTE,
        prix_applique=Decimal("65000"),
        numero_souscription="S-001",
        validation_medicale=None,
        validation_technique=None,
        validation_finale=None,
        validation_finale_notes=None,
        validation_finale_date=None,
    )


def _questionnaire(reponses: dict):
    return SimpleNamespace(reponses=reponses)


class TestSubscriptionDecisionEngineEvaluate:
    def test_approve_simple_dossier(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(35),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "approve"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_reject_age_too_high(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(95),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "reject"
        assert sub.statut == StatutSouscription.REFUSEE

    def test_reject_pregnancy_over_five_months(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({"enceinte": "oui", "mois_grossesse": 7}),
        )
        assert result.decision == "reject"
        assert sub.statut == StatutSouscription.REFUSEE

    def test_approve_pregnancy_answered_no(self):
        """Régression : la clé « enceinte » est toujours envoyée (même « non »)
        par les formulaires — elle ne doit pas déclencher la revue médicale."""
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({
                "enceinte": "non",
                "pregnancy": "non",
                "maladie_chronique": "non",
            }),
        )
        assert result.decision == "approve"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_approve_pregnancy_empty_values(self):
        """Clés présentes mais vides/nulles → pas de revue."""
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({"enceinte": "", "mois_grossesse": None}),
        )
        assert result.decision == "approve"

    def test_approve_photo_base64_not_scanned(self):
        """Régression : la photo médicale base64 contient aléatoirement des
        sous-chaînes comme « sida »/« cancer » — elle ne doit jamais être
        injectée dans la détection d'indices (refus automatique abusif)."""
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({
                "enceinte": "non",
                "malade_souscription": "non",
                "maladie_chronique": "non",
                "voyage_medical": "non",
                "photo_medicale": "data:image/jpeg;base64,xxsidaxxcancerxxdialysexx",
                "photoMedicale": "data:image/jpeg;base64,xxsidaxx",
                "photo_identity": "data:image/jpeg;base64,xxtumeurxx",
            }),
        )
        assert result.decision == "approve"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_review_medical_declared_condition(self):
        """Une réponse « oui » à une question médicale déclenche la revue."""
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({
                "enceinte": "non",
                "maladie_chronique": "oui",
            }),
        )
        assert result.decision == "review"
        assert "medical" in result.review_steps

    def test_pregnancy_up_to_five_months_goes_to_medical_review(self):
        """Guide fonctionnel : grossesse ≤ 5 mois → revue médicale (pas de refus auto)."""
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({"enceinte": "oui", "mois_grossesse": 5, "maladie_chronique": "non"}),
        )
        assert result.decision == "review"
        assert result.primary_step == "medical"
        assert sub.statut == StatutSouscription.EN_ATTENTE_VALIDATION

    def test_pregnancy_with_other_yes_goes_to_review(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(30),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({"enceinte": "oui", "mois_grossesse": 3, "voyage_medical": "oui"}),
        )
        assert result.decision == "review"
        assert result.primary_step == "medical"
        assert sub.statut == StatutSouscription.EN_ATTENTE_VALIDATION
        assert sub.validation_medicale == "pending"

    def test_child_yes_answer_sends_whole_dossier_to_review(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(40),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({
                "maladie_chronique": "non",
                "enfants": [{"nom": "Enfant", "maladie_chronique": "oui", "maladie_chronique_precision": "asthme"}],
            }),
        )
        assert result.decision == "review"
        assert "medical" in result.review_steps

    def test_reject_trip_longer_than_max_days(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(35),
            product=_product(duree_max=365),
            project=_project(days=366),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "reject"
        assert "365" in " ".join(result.reasons)
        assert sub.validation_finale_notes.startswith("Refus automatique")

    def test_reject_known_fraud(self):
        sub = _subscription()
        user = _user(35)
        user.fraude_signalee = True
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=user,
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "reject"
        assert "fraude" in " ".join(result.reasons).lower()

    def test_reject_condition_excluded_by_product(self):
        sub = _subscription()
        product = _product()
        product.exclusions_generales = [
            {"reference": "Exclusion 7", "exclusion": "Maladies mentales", "mots_cles": "schizophrénie, bipolaire"},
        ]
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(35),
            product=product,
            project=_project(),
            questionnaire=_questionnaire({"maladie_chronique": "oui", "maladie_chronique_precision": "Trouble bipolaire"}),
        )
        assert result.decision == "reject"
        assert "bipolaire" in " ".join(result.reasons)

    def test_review_medical_senior(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(74),
            product=_product(age_max=80),
            project=_project(),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "review"
        assert result.primary_step == "medical"
        assert sub.validation_medicale == "pending"

    def test_review_production_long_trip(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(35),
            product=_product(),
            project=_project(days=45),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "review"
        assert "production" in result.review_steps
        assert sub.validation_finale == "pending"
        assert sub.validation_technique is None

    def test_reject_subscriber_minor(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(16),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({}),
        )
        assert result.decision == "reject"
        assert sub.statut == StatutSouscription.REFUSEE
        assert "souscripteur" in " ".join(result.reasons).lower()

    def test_child_traveler_uses_child_age(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(45),
            product=_product(age_min=0, age_max=17),
            project=_project(),
            questionnaire=_questionnaire({}),
            voyageur_age=8,
        )
        assert result.decision == "approve"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_child_traveler_from_admin_questionnaire(self):
        sub = _subscription()
        admin_q = SimpleNamespace(
            reponses={
                "personal": {
                    "fullName": "Enfant Test",
                    "birthDate": "2015-06-15",
                }
            }
        )
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(45),
            product=_product(age_min=0, age_max=17),
            project=_project(),
            questionnaire=_questionnaire({}),
            admin_questionnaire=admin_q,
        )
        assert result.decision == "approve"

    def test_review_production_business_trip(self):
        sub = _subscription()
        result = SubscriptionDecisionEngine.evaluate(
            db=None,
            souscription=sub,
            user=_user(35),
            product=_product(),
            project=_project(),
            questionnaire=_questionnaire({"motif_voyage": "affaires"}),
        )
        assert result.decision == "review"
        assert "production" in result.review_steps


class TestSubscriptionDecisionEngineRecordReview:
    def test_medical_approved_then_production_pending(self):
        sub = _subscription()
        sub.validation_medicale = "pending"
        sub.validation_finale = "pending"
        result = SubscriptionDecisionEngine.record_review(None, sub, "medical", True, 10)
        assert result.decision == "review"
        assert result.primary_step == "production"
        assert sub.validation_medicale == "approved"
        assert sub.statut == StatutSouscription.EN_ATTENTE_VALIDATION

    def test_all_reviews_approved_ready_for_payment(self):
        sub = _subscription()
        sub.statut = StatutSouscription.EN_ATTENTE_VALIDATION
        sub.validation_medicale = "approved"
        sub.validation_finale = "pending"
        result = SubscriptionDecisionEngine.record_review(None, sub, "production", True, 10)
        assert result.decision == "approve"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_legacy_technical_pending_handled_by_production(self):
        # Dossiers routés « technique » avant la fusion : l'agent de production statue.
        sub = _subscription()
        sub.statut = StatutSouscription.EN_ATTENTE_VALIDATION
        sub.validation_medicale = "approved"
        sub.validation_technique = "pending"
        result = SubscriptionDecisionEngine.record_review(None, sub, "production", True, 10)
        assert result.decision == "approve"
        assert sub.validation_technique == "approved"
        assert sub.validation_finale == "approved"
        assert sub.statut == StatutSouscription.EN_ATTENTE_PAIEMENT

    def test_medical_rejected_refuse_subscription(self):
        sub = _subscription()
        sub.statut = StatutSouscription.EN_ATTENTE_VALIDATION
        sub.validation_medicale = "pending"
        result = SubscriptionDecisionEngine.record_review(None, sub, "medical", False, 10, "grossesse risquée")
        assert result.decision == "reject"
        assert sub.statut == StatutSouscription.REFUSEE
        assert sub.validation_medicale == "rejected"
