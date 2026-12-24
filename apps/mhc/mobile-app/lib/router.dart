import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'core/widgets/mh_states.dart';
import 'core/widgets/mh_stripe.dart';
import 'screens/ekyc_nfc_screen.dart';
import 'screens/ekyc_verification_screen.dart';
import 'screens/forgot_password_screen.dart';
import 'screens/home/attestations_screen.dart';
import 'screens/home/ecards_screen.dart';
import 'screens/home/home_screen.dart';
import 'screens/home/notifications_screen.dart';
import 'screens/home/reclamations_screen.dart';
import 'screens/home/reseau_mhc_screen.dart';
import 'screens/login_screen.dart';
import 'screens/profile/change_destination_screen.dart';
import 'screens/profile/enfants_screen.dart';
import 'screens/profile/mon_profil_screen.dart';
import 'screens/profile/profile_change_screen.dart';
import 'screens/profile/profile_edit_screens.dart';
import 'screens/profile/security_screen.dart';
import 'screens/profile/settings_screen.dart';
import 'screens/am/am_shell_screen.dart';
import 'screens/referent/referent_dossier_detail_screen.dart';
import 'screens/referent/referent_invoice_detail_screen.dart';
import 'screens/referent/referent_notifications_screen.dart';
import 'screens/referent/referent_profile_screen.dart';
import 'screens/referent/referent_shell_screen.dart';
import 'screens/register_screen.dart';
import 'screens/verify_email_screen.dart';
import 'screens/splash/splash_screen.dart';
import 'screens/subscription/nouvelle_souscription_screen.dart';
import 'screens/welcome_screen.dart';

final appRouter = GoRouter(
  initialLocation: '/splash',
  errorBuilder: (context, state) => const Scaffold(
    backgroundColor: Colors.transparent,
    body: MhNotFoundView(),
  ),
  routes: [
    // Bande graphique « Bar du bas » en bas de tous les écrans SAUF la page
    // de garde (/welcome) et la page de connexion (/login) — consigne client.
    // Les pages poussées par Navigator.push héritent aussi de la bande puisque
    // leur route de parent en est enveloppée.
    ShellRoute(
      builder: (context, state, child) {
        const noStripe = {'/welcome', '/login'};
        if (noStripe.contains(state.matchedLocation)) return child;
        return MhStripeFrame(child: child);
      },
      routes: [
    GoRoute(
      path: '/splash',
      builder: (context, state) => const SplashScreen(),
    ),
    GoRoute(
      path: '/welcome',
      builder: (context, state) => const WelcomeScreen(),
    ),
    GoRoute(
      path: '/login',
      builder: (context, state) => const LoginScreen(),
    ),
    GoRoute(
      path: '/register',
      builder: (context, state) => const RegisterScreen(),
    ),
    GoRoute(
      path: '/verify-email',
      builder: (context, state) {
        final email = state.uri.queryParameters['email'] ?? '';
        if (email.trim().isEmpty) {
          return const RegisterScreen();
        }
        return VerifyEmailScreen(
          email: email.trim(),
          channel: state.uri.queryParameters['channel'],
          autoSend: state.uri.queryParameters['autosend'] == '1',
        );
      },
    ),
    GoRoute(
      path: '/forgot-password',
      builder: (context, state) => const ForgotPasswordScreen(),
    ),
    GoRoute(
      path: '/home',
      builder: (context, state) {
        final tab = int.tryParse(state.uri.queryParameters['tab'] ?? '') ?? 0;
        return HomeScreen(
          initialTab: tab.clamp(0, 4),
          navToken: state.uri.queryParameters['r'],
        );
      },
    ),
    GoRoute(
      path: '/subscription/new',
      builder: (context, state) {
        final resumeId =
            int.tryParse(state.uri.queryParameters['subscription_id'] ?? '');
        return NouvelleSouscriptionScreen(resumeSubscriptionId: resumeId);
      },
    ),
    GoRoute(
      path: '/ecards',
      builder: (context, state) => const EcardsScreen(),
    ),
    GoRoute(
      path: '/reseau',
      builder: (context, state) => const ReseauMhcScreen(),
    ),
    GoRoute(
      path: '/notifications',
      builder: (context, state) => const NotificationsScreen(),
    ),
    GoRoute(
      path: '/profile',
      builder: (context, state) => const MonProfilScreen(),
    ),
    GoRoute(
      path: '/profile/edit-email',
      builder: (context, state) => const EditEmailScreen(),
    ),
    GoRoute(
      path: '/profile/edit-phone',
      builder: (context, state) => const EditPhoneScreen(),
    ),
    GoRoute(
      path: '/profile/edit-contact',
      builder: (context, state) => const EditContactScreen(),
    ),
    GoRoute(
      path: '/profile/change-destination',
      builder: (context, state) => const ChangeDestinationScreen(),
    ),
    GoRoute(
      path: '/profile/change-request',
      builder: (context, state) => const ProfileChangeScreen(),
    ),
    GoRoute(
      path: '/security',
      builder: (context, state) => const SecurityScreen(),
    ),
    GoRoute(
      path: '/force-change-password',
      builder: (context, state) => const SecurityScreen(forced: true),
    ),
    GoRoute(
      path: '/settings',
      builder: (context, state) => const SettingsScreen(),
    ),
    GoRoute(
      path: '/enfants',
      builder: (context, state) => const EnfantsScreen(),
    ),
    GoRoute(
      path: '/reclamations',
      builder: (context, state) => const ReclamationsScreen(),
    ),
    GoRoute(
      path: '/referent',
      builder: (context, state) {
        final tab = int.tryParse(state.uri.queryParameters['tab'] ?? '') ?? 0;
        final sub = int.tryParse(state.uri.queryParameters['sub'] ?? '') ?? 0;
        return ReferentShellScreen(
          key: ValueKey('referent_${tab}_$sub'),
          initialNavIndex: tab.clamp(0, 3),
          initialSubTab: sub.clamp(0, 1),
        );
      },
    ),
    GoRoute(
      path: '/referent/dossier/:alertId',
      builder: (context, state) {
        final id = int.tryParse(state.pathParameters['alertId'] ?? '') ?? 0;
        return ReferentDossierDetailScreen(alerteId: id);
      },
    ),
    GoRoute(
      path: '/referent/facture/:invoiceId',
      builder: (context, state) {
        final id = int.tryParse(state.pathParameters['invoiceId'] ?? '') ?? 0;
        return ReferentInvoiceDetailScreen(invoiceId: id);
      },
    ),
    GoRoute(
      path: '/referent/notifications',
      builder: (context, state) => const ReferentNotificationsPage(),
    ),
    GoRoute(
      path: '/referent/profil',
      builder: (context, state) => const ReferentProfileScreen(),
    ),
    // Espace « affaires médicales » MHC (D1) : file de validation niveau 2.
    GoRoute(
      path: '/am',
      builder: (context, state) {
        final tab = int.tryParse(state.uri.queryParameters['tab'] ?? '') ?? 0;
        return AmShellScreen(
          key: ValueKey('am_$tab'),
          initialNavIndex: tab.clamp(0, 1),
        );
      },
    ),
    GoRoute(
      path: '/am/notifications',
      builder: (context, state) => const ReferentNotificationsPage(),
    ),
    GoRoute(
      path: '/am/profil',
      builder: (context, state) => const ReferentProfileScreen(),
    ),
    GoRoute(
      path: '/attestations',
      builder: (context, state) => const AttestationsScreen(),
    ),
    // Hub eKYC : crée la session Trusdy via le backend MHC, ouvre le
    // parcours web hébergé ou la lecture NFC native.
    // Entry: /ekyc-verification?subscription=<id optionnel>
    GoRoute(
      path: '/ekyc-verification',
      builder: (context, state) {
        final sub =
            int.tryParse(state.uri.queryParameters['subscription'] ?? '');
        return EkycVerificationScreen(souscriptionId: sub);
      },
    ),
    // Lecture NFC du passeport dans un parcours eKYC Trusdy.
    // Entry: /ekyc-nfc?url=<verification_url encodé>
    GoRoute(
      path: '/ekyc-nfc',
      builder: (context, state) {
        final url = state.uri.queryParameters['url'] ?? '';
        if (url.isEmpty) {
          return const Scaffold(body: MhNotFoundView());
        }
        return EkycNfcScreen(verificationUrl: url);
      },
    ),
      ],
    ),
  ],
);
