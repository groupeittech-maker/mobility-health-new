import 'product.dart';

/// Souscription (SouscriptionResponse simplifié pour la liste).
class SubscriptionModel {
  final int id;
  final String numeroSouscription;
  final double prixApplique;
  final double? primeAssurance;
  final double? coutPolice;
  final double? fraisServices;
  final double? taxesTotal;
  final List<Map<String, dynamic>>? taxes;
  final DateTime dateDebut;
  final DateTime? dateFin;
  final String statut;
  final String? notes;
  final int userId;
  final int produitAssuranceId;
  final int? projetVoyageId;
  final ProductModel? produitAssurance;
  final ProjetVoyageModel? projetVoyage;
  final DateTime createdAt;
  final DateTime updatedAt;
  final String? demandeResiliation;
  final DateTime? demandeResiliationDate;
  final String? demandeResiliationNotes;
  /// Demande d'informations MHC en attente (§4.2 : réponse sous 48 h).
  final String? infoDemandeeMessage;
  final DateTime? infoDemandeeAt;
  /// Libellé calculé côté serveur : « Clôturée » (fin de dossier sinistre)
  /// ou « Annulée » (avenant 102) quand statut == resiliee.
  final String? statutLibelle;

  SubscriptionModel({
    required this.id,
    required this.numeroSouscription,
    required this.prixApplique,
    this.primeAssurance,
    this.coutPolice,
    this.fraisServices,
    this.taxesTotal,
    this.taxes,
    required this.dateDebut,
    this.dateFin,
    required this.statut,
    this.notes,
    required this.userId,
    required this.produitAssuranceId,
    this.projetVoyageId,
    this.produitAssurance,
    this.projetVoyage,
    required this.createdAt,
    required this.updatedAt,
    this.demandeResiliation,
    this.demandeResiliationDate,
    this.demandeResiliationNotes,
    this.infoDemandeeMessage,
    this.infoDemandeeAt,
    this.statutLibelle,
  });

  bool get isActive => statut == 'active';
  bool get hasPendingResiliation => demandeResiliation == 'pending';
  bool get canRequestResiliation => isActive && demandeResiliation != 'pending' && demandeResiliation != 'approved';
  bool get isPending => statut == 'en_attente' || statut == 'pending';
  bool get isExpired => statut == 'expiree' || statut == 'expired';

  factory SubscriptionModel.fromJson(Map<String, dynamic> json) {
    return SubscriptionModel(
      id: json['id'] as int,
      numeroSouscription: json['numero_souscription'] as String? ?? '',
      prixApplique: (json['prix_applique'] is num)
          ? (json['prix_applique'] as num).toDouble()
          : double.tryParse(json['prix_applique']?.toString() ?? '0') ?? 0,
      primeAssurance: json['prime_assurance'] != null
          ? ((json['prime_assurance'] is num)
              ? (json['prime_assurance'] as num).toDouble()
              : double.tryParse(json['prime_assurance'].toString()))
          : null,
      coutPolice: json['cout_police'] != null
          ? ((json['cout_police'] is num)
              ? (json['cout_police'] as num).toDouble()
              : double.tryParse(json['cout_police'].toString()))
          : null,
      fraisServices: json['frais_services'] != null
          ? ((json['frais_services'] is num)
              ? (json['frais_services'] as num).toDouble()
              : double.tryParse(json['frais_services'].toString()))
          : null,
      taxesTotal: json['taxes_total'] != null
          ? ((json['taxes_total'] is num)
              ? (json['taxes_total'] as num).toDouble()
              : double.tryParse(json['taxes_total'].toString()))
          : null,
      taxes: (json['taxes'] as List<dynamic>?)?.map((t) => Map<String, dynamic>.from(t as Map)).toList(),
      dateDebut: DateTime.tryParse(json['date_debut']?.toString() ?? '') ?? DateTime.now(),
      dateFin: json['date_fin'] != null ? DateTime.tryParse(json['date_fin'].toString()) : null,
      statut: (json['statut'] as String? ?? 'en_attente').toString().toLowerCase(),
      notes: json['notes'] as String?,
      userId: json['user_id'] as int,
      produitAssuranceId: json['produit_assurance_id'] as int,
      projetVoyageId: json['projet_voyage_id'] as int?,
      produitAssurance: json['produit_assurance'] != null
          ? ProductModel.fromJson(json['produit_assurance'] as Map<String, dynamic>)
          : null,
      projetVoyage: json['projet_voyage'] != null
          ? ProjetVoyageModel.fromJson(json['projet_voyage'] as Map<String, dynamic>)
          : null,
      createdAt: DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt: DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
      demandeResiliation: json['demande_resiliation'] as String?,
      demandeResiliationDate: json['demande_resiliation_date'] != null
          ? DateTime.tryParse(json['demande_resiliation_date'].toString())
          : null,
      demandeResiliationNotes: json['demande_resiliation_notes'] as String?,
      infoDemandeeMessage: json['info_demandee_message'] as String?,
      infoDemandeeAt: json['info_demandee_at'] != null
          ? DateTime.tryParse(json['info_demandee_at'].toString())
          : null,
      statutLibelle: json['statut_libelle'] as String?,
    );
  }
}

/// Projet de voyage (pour souscription).
class ProjetVoyageModel {
  final int id;
  final int userId;
  final String titre;
  final String? description;
  final String destination;
  final int? destinationCountryId;
  final String? destinationCountryName;
  final String? destinationDisplay;
  final DateTime dateDepart;
  final DateTime? dateRetour;
  final int nombreParticipants;
  final String statut;
  final String? notes;
  /// Mineurs assurés structurés (champ `mineurs` du projet, kit MyMHC).
  final List<ProjetMineurModel> mineurs;
  final DateTime createdAt;
  final DateTime updatedAt;

  ProjetVoyageModel({
    required this.id,
    required this.userId,
    required this.titre,
    this.description,
    required this.destination,
    this.destinationCountryId,
    this.destinationCountryName,
    this.destinationDisplay,
    required this.dateDepart,
    this.dateRetour,
    this.nombreParticipants = 1,
    required this.statut,
    this.notes,
    this.mineurs = const [],
    required this.createdAt,
    required this.updatedAt,
  });

  factory ProjetVoyageModel.fromJson(Map<String, dynamic> json) {
    return ProjetVoyageModel(
      id: json['id'] as int,
      userId: json['user_id'] as int,
      titre: json['titre'] as String? ?? '',
      description: json['description'] as String?,
      destination: json['destination'] as String? ?? '',
      destinationCountryId: json['destination_country_id'] as int?,
      destinationCountryName: json['destination_country_name'] as String?,
      destinationDisplay: json['destination_display'] as String?,
      dateDepart: DateTime.tryParse(json['date_depart']?.toString() ?? '') ?? DateTime.now(),
      dateRetour: json['date_retour'] != null ? DateTime.tryParse(json['date_retour'].toString()) : null,
      nombreParticipants: json['nombre_participants'] as int? ?? 1,
      statut: json['statut'] as String? ?? 'en_planification',
      notes: json['notes'] as String?,
      mineurs: (json['mineurs'] is List)
          ? (json['mineurs'] as List)
              .whereType<Map<String, dynamic>>()
              .map(ProjetMineurModel.fromJson)
              .toList()
          : const [],
      createdAt: DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt: DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}

/// Enfant mineur assuré rattaché à un voyage (champ `mineurs` du projet).
class ProjetMineurModel {
  final String nom;
  final String? dateNaissance;
  final String? numeroPasseport;
  final String? validitePasseport;

  const ProjetMineurModel({
    required this.nom,
    this.dateNaissance,
    this.numeroPasseport,
    this.validitePasseport,
  });

  factory ProjetMineurModel.fromJson(Map<String, dynamic> json) {
    return ProjetMineurModel(
      nom: json['nom']?.toString() ?? '',
      dateNaissance: json['date_naissance']?.toString(),
      numeroPasseport: json['numero_passeport']?.toString(),
      validitePasseport: json['validite_passeport']?.toString(),
    );
  }
}
