import '../core/network/api_client.dart';

/// API « affaires médicales » (agent médical MHC / superviseur / conformité /
/// medical_reviewer) : file de validation niveau 2 + éléments escaladés.
/// Aligné sur la page web medical-validations.html.
class AmMedicalService {
  AmMedicalService._();
  static final AmMedicalService instance = AmMedicalService._();

  final ApiClient _api = ApiClient();

  /// GET /medical/validations/pending → {reports: [...], care_documents: [...]}.
  /// Déclenche aussi l'escalade des éléments bloqués chez le médecin-conseil.
  Future<Map<String, dynamic>> fetchPendingValidations() async {
    final data = await _api.get<Map<String, dynamic>>(
      '/medical/validations/pending',
      fromJson: (d) => d as Map<String, dynamic>,
    );
    return Map<String, dynamic>.from(data);
  }

  /// POST /medical/medical-reports/{id}/validate — niveau 2 (ou niveau 1 si
  /// le rapport est escaladé).
  Future<Map<String, dynamic>> validateMedicalReport(
    int reportId, {
    required bool approve,
    String? commentaire,
  }) async {
    final data = await _api.post<Map<String, dynamic>>(
      '/medical/medical-reports/$reportId/validate',
      body: {
        'decision': approve ? 'accorde' : 'refuse',
        if (commentaire != null && commentaire.trim().isNotEmpty)
          'commentaire': commentaire.trim(),
      },
      fromJson: (d) => d as Map<String, dynamic>,
    );
    return Map<String, dynamic>.from(data);
  }

  /// POST /mhc/care-documents/{id}/validation — validation/refus d'un bon.
  Future<Map<String, dynamic>> validateCareDocument(
    int documentId, {
    required bool approve,
    String? notes,
  }) async {
    final data = await _api.post<Map<String, dynamic>>(
      '/mhc/care-documents/$documentId/validation',
      body: {
        'approve': approve,
        if (notes != null && notes.trim().isNotEmpty) 'notes': notes.trim(),
      },
      fromJson: (d) => d as Map<String, dynamic>,
    );
    return Map<String, dynamic>.from(data);
  }
}
