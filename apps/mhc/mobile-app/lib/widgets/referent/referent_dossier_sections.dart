import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/utils/json_value.dart';

/// Affichage du dossier patient (civil + questionnaire médical) aligné web.
class ReferentPatientDossierSection extends StatelessWidget {
  const ReferentPatientDossierSection({
    super.key,
    required this.alerte,
    required this.sinistre,
  });

  final Map<String, dynamic>? alerte;
  final Map<String, dynamic>? sinistre;

  @override
  Widget build(BuildContext context) {
    final patient = sinistre?['patient'];
    final patientMap = patient is Map ? Map<String, dynamic>.from(patient) : <String, dynamic>{};
    final questionnaire = sinistre?['medical_questionnaire'];
    final civilRows = _buildCivilRows(patientMap);
    final medicalRows = _buildMedicalRows(questionnaire);

    if (civilRows.isEmpty && medicalRows.isEmpty) {
      return const SizedBox.shrink();
    }

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Dossier patient',
              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
            ),
            if (questionnaire is Map && questionnaire['version'] != null) ...[
              const SizedBox(height: 4),
              Text(
                'Questionnaire v${questionnaire['version']}',
                style: TextStyle(fontSize: 12, color: Colors.grey.shade600),
              ),
            ],
            const Divider(height: 20),
            if (civilRows.isNotEmpty) ...[
              const Text('Informations civiles', style: TextStyle(fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
              _PatientHeader(alerte: alerte),
              ...civilRows,
              if (medicalRows.isNotEmpty) const SizedBox(height: 16),
            ],
            if (medicalRows.isNotEmpty) ...[
              const Text('Questionnaire médical', style: TextStyle(fontWeight: FontWeight.w600)),
              const SizedBox(height: 8),
              ...medicalRows,
            ],
          ],
        ),
      ),
    );
  }

  List<Widget> _buildCivilRows(Map<String, dynamic> patient) {
    final name = patient['full_name']?.toString() ??
        (alerte?['user_full_name']?.toString()) ??
        'Utilisateur #${patient['id'] ?? alerte?['user_id'] ?? '—'}';
    final email = patient['email']?.toString() ?? alerte?['user_email']?.toString();
    final numSin = sinistre?['numero_sinistre']?.toString();
    final numAlert = alerte?['numero_alerte']?.toString() ?? '#${alerte?['id'] ?? '—'}';
    final sous = sinistre?['numero_souscription']?.toString() ??
        (sinistre?['souscription_id'] != null ? 'Souscription #${sinistre!['souscription_id']}' : null);
    final priorite = alerte?['priorite']?.toString();
    final adresse = alerte?['adresse']?.toString();
    final latStr = formatJsonCoord(alerte?['latitude']);
    final lngStr = formatJsonCoord(alerte?['longitude']);
    final gps = latStr != null && lngStr != null ? '$latStr, $lngStr' : null;

    return [
      _kv('Patient', name),
      if (email != null && email.isNotEmpty) _kv('Email', email),
      if (numSin != null && numSin.isNotEmpty) _kv('N° sinistre', numSin),
      _kv("N° alerte", numAlert),
      if (sous != null) _kv('Souscription', sous),
      if (priorite != null) _kv('Priorité', priorite),
      if (adresse != null && adresse.isNotEmpty) _kv('Adresse', adresse),
      if (gps != null) _kv('Coordonnées GPS', gps),
    ];
  }

  List<Widget> _buildMedicalRows(dynamic questionnaire) {
    if (questionnaire is! Map) return [];
    final reponses = questionnaire['reponses'];
    if (reponses is! Map) return [];

    const skipKeys = {
      'mode', 'consentement', 'consent', 'accepte_conditions', 'modePaiement',
      'photo', 'photoMedicale', 'photo_medicale', 'photoIdentity', 'photo_identity',
      'identityPhoto', 'identity_photo', 'signature', 'technical', 'meta',
    };
    const labelMap = {
      // Clés FR snake_case (app mobile)
      'maladies_chroniques': 'Maladies chroniques',
      'traitements_en_cours': 'Traitements en cours',
      'enceinte': 'Grossesse',
      'antecedents_recents': 'Antécédents récents',
      'allergies': 'Allergies',
      'groupe_sanguin': 'Groupe sanguin',
      'poids': 'Poids',
      'taille': 'Taille',
      'fumeur': 'Fumeur',
      'alcool': 'Consommation alcool',
      'sport': 'Activité sportive',
      'hospitalisations_recentes': 'Hospitalisations récentes',
      'chirurgies_recentes': 'Chirurgies récentes',
      'medicaments': 'Médicaments',
      'symptomes': 'Symptômes',
      'diagnostic': 'Diagnostic déclaré',
      // Clés camelCase (formulaire web)
      'chronicDiseases': 'Maladies chroniques',
      'regularTreatment': 'Traitement régulier',
      'treatmentDetails': 'Détail du traitement',
      'recentHospitalization': 'Hospitalisation récente',
      'hospitalizationDetails': 'Détail hospitalisation',
      'recentSurgery': 'Chirurgie récente',
      'surgeryDetails': 'Détail chirurgie',
      'symptoms': 'Symptômes',
      'infectiousDiseases': 'Maladies infectieuses',
      'riskySports': 'Sports à risque',
      'medicalEquipment': 'Équipement médical',
      'equipmentDetails': 'Détail équipement',
      'pregnant': 'Grossesse',
      'bloodGroup': 'Groupe sanguin',
      'weight': 'Poids',
      'height': 'Taille',
      'smoker': 'Fumeur',
      'alcohol': 'Consommation alcool',
      'medications': 'Médicaments',
      'allergyDetails': 'Détail allergies',
      'chronicDiseaseDetails': 'Détail maladies chroniques',
    };

    final rows = <Widget>[];
    for (final entry in reponses.entries) {
      final key = entry.key.toString();
      if (skipKeys.contains(key)) continue;
      final lower = key.toLowerCase();
      if (lower.contains('photo') || lower.contains('image') || lower.contains('signature')) continue;
      final value = _formatMedicalValue(entry.value);
      if (value == null || value.isEmpty) continue;
      final label = labelMap[key] ?? _humanizeKey(key);
      rows.add(_kv(label, value));
    }
    return rows;
  }

  String? _formatMedicalValue(dynamic value) {
    if (value == null) return null;
    if (value is bool) return value ? 'Oui' : 'Non';
    if (value is List) {
      if (value.isEmpty) return null;
      return value.map((e) => _formatMedicalValue(e) ?? e.toString()).join(', ');
    }
    if (value is Map) {
      return value.entries
          .where((e) => _formatMedicalValue(e.value) != null)
          .map((e) => '${_humanizeKey(e.key.toString())} : ${_formatMedicalValue(e.value)}')
          .join('\n');
    }
    final s = value.toString().trim();
    if (s.isEmpty) return null;
    switch (s.toLowerCase()) {
      case 'oui':
      case 'yes':
      case 'true':
        return 'Oui';
      case 'non':
      case 'no':
      case 'false':
        return 'Non';
      default:
        return s;
    }
  }

  String _humanizeKey(String key) {
    return key.replaceAll('_', ' ').replaceFirstMapped(RegExp(r'^\w'), (m) => m.group(0)!.toUpperCase());
  }

  Widget _kv(String k, String v) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 130,
            child: Text(k, style: TextStyle(color: Colors.grey.shade700, fontSize: 13)),
          ),
          Expanded(child: Text(v, style: const TextStyle(fontSize: 14))),
        ],
      ),
    );
  }
}

/// Statut décision médicale urgence (aligné web).
class ReferentMedicalDecisionBanner extends StatelessWidget {
  const ReferentMedicalDecisionBanner({super.key, required this.workflowSteps});

  final List<dynamic> workflowSteps;

  Map<String, dynamic>? get _urgenceStep {
    for (final step in workflowSteps) {
      if (step is Map && step['step_key'] == 'verification_urgence') {
        return Map<String, dynamic>.from(step);
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final step = _urgenceStep;
    if (step == null) return const SizedBox.shrink();

    final statut = step['statut']?.toString();
    final notes = step['details'] is Map ? step['details']['notes']?.toString() : null;
    String message;
    Color color;
    IconData icon;

    switch (statut) {
      case 'completed':
        message = 'Alerte confirmée par un médecin${notes != null && notes.isNotEmpty ? ' • $notes' : ''}';
        color = Colors.green.shade50;
        icon = Icons.check_circle_outline;
        break;
      case 'cancelled':
        message = 'Alerte refusée${notes != null && notes.isNotEmpty ? ' • $notes' : ''}';
        color = Colors.orange.shade50;
        icon = Icons.cancel_outlined;
        break;
      default:
        message = 'Décision médicale attendue : confirmez ou refusez la véracité de l\'urgence.';
        color = Colors.blue.shade50;
        icon = Icons.medical_information_outlined;
    }

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      color: color,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 22),
            const SizedBox(width: 12),
            Expanded(child: Text(message, style: const TextStyle(fontSize: 14))),
          ],
        ),
      ),
    );
  }
}

/// Photo du bénéficiaire + position GPS avec ouverture dans l'app cartes.
class _PatientHeader extends StatelessWidget {
  const _PatientHeader({required this.alerte});

  final Map<String, dynamic>? alerte;

  @override
  Widget build(BuildContext context) {
    final photo = alerte?['user_photo_url']?.toString();
    final name = alerte?['user_full_name']?.toString() ?? '';
    final latStr = formatJsonCoord(alerte?['latitude']);
    final lngStr = formatJsonCoord(alerte?['longitude']);
    final hasGps = latStr != null && lngStr != null;

    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          _PhotoAvatar(photo: photo, name: name),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (name.isNotEmpty)
                  Text(name, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                if (hasGps) ...[
                  const SizedBox(height: 4),
                  InkWell(
                    onTap: () => _openMap(latStr, lngStr),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.place_outlined, size: 16, color: Colors.blue),
                        const SizedBox(width: 4),
                        Flexible(
                          child: Text(
                            '$latStr, $lngStr — ouvrir la carte',
                            style: const TextStyle(
                              fontSize: 12,
                              color: Colors.blue,
                              decoration: TextDecoration.underline,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _openMap(String lat, String lng) async {
    final geo = Uri.parse('geo:$lat,$lng?q=$lat,$lng');
    if (await canLaunchUrl(geo)) {
      await launchUrl(geo);
      return;
    }
    final web = Uri.parse('https://www.google.com/maps/search/?api=1&query=$lat,$lng');
    if (await canLaunchUrl(web)) await launchUrl(web, mode: LaunchMode.externalApplication);
  }
}

class _PhotoAvatar extends StatelessWidget {
  const _PhotoAvatar({required this.photo, required this.name});

  final String? photo;
  final String name;

  @override
  Widget build(BuildContext context) {
    ImageProvider? image;
    final p = photo;
    if (p != null && p.isNotEmpty) {
      if (p.startsWith('data:image')) {
        final comma = p.indexOf(',');
        if (comma > 0) {
          try {
            image = MemoryImage(base64Decode(p.substring(comma + 1)));
          } catch (_) {}
        }
      } else if (p.startsWith('http')) {
        image = NetworkImage(p);
      }
    }
    return CircleAvatar(
      radius: 26,
      backgroundColor: Colors.blueGrey.shade100,
      backgroundImage: image,
      child: image == null
          ? Text(
              name.isNotEmpty ? name.trim()[0].toUpperCase() : '?',
              style: const TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
            )
          : null,
    );
  }
}
