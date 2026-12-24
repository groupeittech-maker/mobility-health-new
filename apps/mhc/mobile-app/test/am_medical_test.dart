import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:mobility_health_mobile/models/user.dart';
import 'package:mobility_health_mobile/screens/am/am_pending_page.dart';

UserModel _user(String role) => UserModel(
      id: 1,
      email: 'a@b.c',
      username: 'am',
      isActive: true,
      role: role,
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('D1 — rôle affaires médicales', () {
    test('isAmMedicalRole reconnaît les profils AM', () {
      expect(_user('agent_medical_mhc').isAmMedicalRole, isTrue);
      expect(_user('superviseur_affaires_medicales').isAmMedicalRole, isTrue);
      expect(_user('agent_conformite_medical').isAmMedicalRole, isTrue);
      expect(_user('medical_reviewer').isAmMedicalRole, isTrue);
      expect(_user('user').isAmMedicalRole, isFalse);
      expect(_user('medecin_referent_mh').isAmMedicalRole, isFalse);
    });
  });

  group('D1 — file de validations AM', () {
    final report = {
      'id': 5,
      'stay_id': 9,
      'stay_date_entree': '2026-12-01T10:00:00',
      'stay_date_sortie': null,
      'assure_nom': 'Jane Bénéficiaire',
      'motif_hospitalisation': 'Fièvre persistante',
      'report_type': 'final',
      'resume': 'Séjour sous observation',
      'statut': 'validee_mc',
      'escalated': false,
    };
    final doc = {
      'document_id': 41,
      'sinistre_id': 7,
      'document_type': 'bh',
      'numero': 'BPH-00041',
      'titre': "Bon d'hospitalisation",
      'groupe_attendu': 'pole_medical_mhc',
      'assure_nom': 'Jane Bénéficiaire',
      'numero_sinistre': 'SIN-0007',
    };

    Widget wrap(Widget child) => MaterialApp(home: Scaffold(body: child));

    testWidgets('liste les rapports avec badge niveau et état', (tester) async {
      await tester.pumpWidget(wrap(AmPendingPage(
        kind: AmPendingKind.reports,
        items: [report],
        loading: false,
        onRefresh: () async {},
      )));
      await tester.pump();
      expect(find.text('Jane Bénéficiaire'), findsOneWidget);
      expect(find.text('Attente 2e val.'), findsOneWidget);
      expect(find.textContaining('Rapport final'), findsOneWidget);
      expect(find.textContaining('en cours'), findsOneWidget);
    });

    testWidgets('liste les bons avec titre, numéro et groupe attendu',
        (tester) async {
      await tester.pumpWidget(wrap(AmPendingPage(
        kind: AmPendingKind.documents,
        items: [doc],
        loading: false,
        onRefresh: () async {},
      )));
      await tester.pump();
      expect(find.text("Bon d'hospitalisation"), findsOneWidget);
      expect(find.textContaining('BPH-00041'), findsOneWidget);
      expect(find.text('pole_medical_mhc'), findsOneWidget);
    });

    testWidgets('le refus sans motif ne soumet pas et affiche un avertissement',
        (tester) async {
      await tester.pumpWidget(wrap(AmPendingPage(
        kind: AmPendingKind.reports,
        items: [report],
        loading: false,
        onRefresh: () async {},
      )));
      await tester.pump();
      await tester.tap(find.text('Jane Bénéficiaire'));
      await tester.pumpAndSettle();
      expect(find.text('Accorder'), findsOneWidget);
      expect(find.text('Refuser'), findsOneWidget);
      await tester.tap(find.text('Refuser'));
      await tester.pump();
      expect(find.text('Le motif du refus est obligatoire.'), findsOneWidget);
    });

    testWidgets('un bon propose l\'ouverture du PDF', (tester) async {
      await tester.pumpWidget(wrap(AmPendingPage(
        kind: AmPendingKind.documents,
        items: [doc],
        loading: false,
        onRefresh: () async {},
      )));
      await tester.pump();
      await tester.tap(find.text("Bon d'hospitalisation"));
      await tester.pumpAndSettle();
      expect(find.text('Voir le bon (PDF)'), findsOneWidget);
      expect(find.textContaining('BPH-00041'), findsWidgets);
    });
  });
}
