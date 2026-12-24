import 'dart:async';

import 'package:flutter/material.dart';
import 'package:dio/dio.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/constants/app_colors.dart';
import '../../core/constants/mh_layout.dart';
import '../../core/utils/api_error_helper.dart';
import '../../core/widgets/mh_text_highlight.dart';
import '../../services/api_services.dart';
import '../../services/ekyc_session_service.dart';

/// Étape 4 : Paiement – "Payer maintenant" appelle le backend pour confirmer le paiement
/// et générer l'attestation provisoire (une seule source, comme l'app web).
class StepPaiementScreen extends StatefulWidget {
  const StepPaiementScreen({
    super.key,
    required this.subscriptionId,
    required this.montant,
    this.primeAssurance,
    this.coutPolice,
    this.fraisServices,
    this.taxesTotal,
    this.taxes,
    this.age,
    this.recapAssureur,
    this.recapProduit,
    this.recapDestination,
    this.recapDates,
    this.recapAssure,
    this.recapLogoUrl,
    this.onDossierStateChanged,
    required this.onContinue,
  });

  final int subscriptionId;
  final double montant;
  final double? primeAssurance;
  final double? coutPolice;
  final double? fraisServices;
  final double? taxesTotal;
  final List<Map<String, dynamic>>? taxes;
  final int? age;
  /// Récapitulatif de souscription (kit) : assureur et logo, destination,
  /// dates, assuré — affiché avant le décompte et le paiement.
  final String? recapAssureur;
  final String? recapProduit;
  final String? recapDestination;
  final String? recapDates;
  final String? recapAssure;
  final String? recapLogoUrl;
  /// Notifie le parent quand le dossier passe en revue/approuvé/refusé —
  /// les étapes précédentes du formulaire sont alors verrouillées.
  final void Function(String? dossierState)? onDossierStateChanged;
  final VoidCallback onContinue;

  @override
  State<StepPaiementScreen> createState() => _StepPaiementScreenState();
}

/// Moyens de paiement (alignés sur le web payment-checkout.html)
const _paymentMethods = [
  MapEntry('carte_bancaire', 'Carte bancaire'),
  MapEntry('mobile_money_mtn', 'Mobile Money (MTN)'),
  MapEntry('mobile_money_orange', 'Mobile Money (Orange)'),
  MapEntry('virement', 'Virement bancaire'),
];

class _StepPaiementScreenState extends State<StepPaiementScreen> {
  final PaymentsService _paymentsService = PaymentsService();
  final SubscriptionsService _subscriptionsService = SubscriptionsService();
  bool _loading = false;
  String? _error;
  String _selectedMethod = 'carte_bancaire';
  /// Acceptation explicite des conditions (kit) : conditionne le passage
  /// au paiement (« Soumettre le dossier » reste bloqué tant qu'elle
  /// n'est pas cochée).
  bool _acceptConditions = false;

  /// État du dossier : to_submit | approved | in_review | refused
  String _dossierState = 'to_submit';
  List<String> _decisionReasons = const [];

  /// Vérification d'identité (souscriptions voyage) : statut de la dernière
  /// session eKYC. Le paiement est bloqué tant qu'elle n'est pas VERIFIED —
  /// l'écran propose alors de (re)lancer la vérification au lieu de laisser
  /// l'utilisateur sans recours devant un simple message d'erreur.
  String? _ekycStatus;
  bool _ekycIsVerified = false;
  bool _isVoyage = false;

  /// Retour à l'accueil. L'écran peut avoir été ouvert par Navigator.push
  /// (reprise d'une souscription depuis le tableau de bord, l'historique ou
  /// la liste filtrée) : context.go() naviguerait sous la route impérative,
  /// qui resterait affichée — on la dépile donc d'abord.
  void _goHomeTab(int tab) {
    Navigator.of(context).popUntil((route) => route.isFirst);
    context.go('/home?tab=$tab&r=${DateTime.now().millisecondsSinceEpoch}');
  }

  /// Paiement externe (AfriPaie) en attente de validation :
  /// push USSD à composer sur le téléphone ou page de checkout ouverte.
  bool _paymentPending = false;
  int? _pendingPaymentId;
  String? _pendingPaymentUrl;
  String? _pendingInstructions;
  bool _pollTimedOut = false;
  Timer? _pollTimer;

  @override
  void initState() {
    super.initState();
    _syncDossierState();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    super.dispose();
  }

  /// Resynchronise l'état du dossier avec le statut serveur (ré-ouverture écran
  /// ou vérification manuelle — une revue humaine peut prendre plusieurs jours).
  Future<void> _syncDossierState({bool showFeedback = false}) async {
    try {
      final sub = await _subscriptionsService.getSubscription(widget.subscriptionId);
      if (!mounted) return;
      final previous = _dossierState;
      String? ekycStatus;
      var ekycIsVerified = false;
      if (sub.projetVoyageId != null) {
        try {
          final ekyc = await EkycSessionService.instance
              .getLatestForSouscription(widget.subscriptionId);
          ekycStatus = ekyc?.status.toUpperCase();
          ekycIsVerified = ekyc != null &&
              (ekycStatus == 'VERIFIED' || ekyc.isVerified);
        } catch (_) {
          // Statut eKYC illisible : le pré-contrôle de _payNow tranchera.
        }
      }
      if (!mounted) return;
      setState(() {
        if (sub.statut == 'en_attente_paiement') {
          _dossierState = 'approved';
        } else if (sub.statut == 'en_attente_validation') {
          _dossierState = 'in_review';
        } else if (sub.statut == 'refusee') {
          _dossierState = 'refused';
        }
        _isVoyage = sub.projetVoyageId != null;
        _ekycStatus = ekycStatus;
        _ekycIsVerified = ekycIsVerified;
      });
      widget.onDossierStateChanged?.call(_dossierState);
      if (showFeedback && _dossierState == 'in_review' && previous == 'in_review') {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Le dossier est toujours en cours de validation.'),
          ),
        );
      }
    } catch (e) {
      if (mounted && showFeedback) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Impossible de vérifier le statut pour le moment.')),
        );
      }
    }
  }

  /// « Soumettre le dossier » : le moteur de décision évalue le dossier.
  /// approve → le paiement devient disponible ; review → validation humaine ;
  /// reject → dossier refusé.
  Future<void> _submitDossier() async {
    setState(() {
      _loading = true;
      _error = null;
      _decisionReasons = const [];
    });
    try {
      final result = await _subscriptionsService.evaluateSubscription(
        widget.subscriptionId,
        voyageurAge: widget.age,
      );
      final decision = (result['decision'] ?? '').toString();
      final reasons = (result['reasons'] as List<dynamic>?)
              ?.map((e) => e.toString())
              .toList() ??
          const <String>[];
      if (!mounted) return;
      setState(() {
        _loading = false;
        _decisionReasons = reasons;
        if (decision == 'approve') {
          _dossierState = 'approved';
        } else if (decision == 'review') {
          _dossierState = 'in_review';
        } else {
          _dossierState = 'refused';
        }
      });
      widget.onDossierStateChanged?.call(_dossierState);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = apiErrorToUserMessage(e);
      });
    }
  }

  /// Confirme le paiement côté backend : crée le paiement et l'attestation provisoire (comme le web).
  Future<void> _payNow() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final subscription = await _subscriptionsService.getSubscription(widget.subscriptionId);
      // eKYC obligatoire (souscriptions voyage) : le paiement exige une
      // identité VERIFIED — en revue manuelle, l'assuré attend le verdict.
      // Le backend applique la même règle (409) ; ce pré-contrôle évite
      // de lancer AfriPaie et clarifie l'attente.
      if (subscription.projetVoyageId != null) {
        final ekyc = await EkycSessionService.instance
            .getLatestForSouscription(widget.subscriptionId);
        // is_verified tient compte du cas REVIEW/REJECTED levé par la revue
        // production (validation_technique approuvée) : le backend autorise
        // alors le paiement même si le dernier statut eKYC n'est pas VERIFIED.
        final cleared = ekyc != null &&
            (ekyc.status.toUpperCase() == 'VERIFIED' || ekyc.isVerified);
        if (!cleared) {
          final st = ekyc?.status.toUpperCase();
          final message = st == 'REVIEW'
              ? 'Votre vérification d\'identité est en cours d\'analyse par nos équipes. Vous pourrez payer dès qu\'elle sera validée.'
              : (st == 'REJECTED' || st == 'EXPIRED')
                  ? 'Votre vérification d\'identité a échoué ou a expiré. Veuillez la recommencer avant de payer.'
                  : 'La vérification d\'identité (eKYC) est requise avant le paiement.';
          setState(() {
            _loading = false;
            _error = message;
          });
          return;
        }
      }
      double montant = subscription.prixApplique > 0 ? subscription.prixApplique : widget.montant;
      if (montant <= 0 &&
          subscription.primeAssurance != null &&
          subscription.fraisServices != null) {
        montant = subscription.primeAssurance! +
            (subscription.coutPolice ?? 0) +
            subscription.fraisServices! +
            (subscription.taxesTotal ?? 0);
      }
      if (montant <= 0) {
        throw Exception('Montant de paiement invalide pour cette souscription.');
      }
      final res = await _paymentsService.confirm(
        subscriptionId: widget.subscriptionId,
        montant: montant,
        methodePaiement: _selectedMethod,
        age: widget.age,
      );
      if (!mounted) return;
      final status = (res['payment_status'] ?? '').toString().toLowerCase();
      if (status == 'valide') {
        // Paiement déjà validé (mode stub ou paiement existant) : attestation.
        SubscriptionsService.clearSubscriptionsCache();
        AttestationsService.clearUserAttestationsCache();
        setState(() => _loading = false);
        widget.onContinue();
        return;
      }
      if (status == 'echoue' || status == 'rembourse') {
        setState(() {
          _loading = false;
          _error = 'Le paiement a été refusé. Vous pouvez réessayer.';
        });
        return;
      }
      // en_attente / en_cours : paiement externe (AfriPaie) à finaliser par
      // l'utilisateur — push USSD sur son téléphone ou page de checkout.
      _beginExternalPayment(res);
    } catch (e) {
      if (mounted) {
        String message = apiErrorToUserMessage(e);
        if (e is DioException) {
          final detail = e.response?.data is Map<String, dynamic>
              ? (e.response?.data as Map<String, dynamic>)['detail']
              : null;
          if (detail is String && detail.trim().isNotEmpty) {
            message = detail;
          }
        }
        setState(() {
          _loading = false;
          _error = message;
        });
      }
    }
  }

  /// Mode live : le backend a créé l'opération chez l'agrégateur (AfriPaie).
  /// On ouvre la page de paiement si fournie, on affiche les instructions
  /// (push USSD…) et on surveille le statut jusqu'à validation du webhook.
  void _beginExternalPayment(Map<String, dynamic> res) {
    final url = res['payment_url']?.toString();
    final instructions = res['payment_instructions']?.toString();
    setState(() {
      _loading = false;
      _paymentPending = true;
      _pollTimedOut = false;
      _pendingPaymentId = (res['payment_id'] as num?)?.toInt();
      _pendingPaymentUrl = (url != null && url.isNotEmpty) ? url : null;
      _pendingInstructions =
          (instructions != null && instructions.isNotEmpty) ? instructions : null;
    });
    if (_pendingPaymentUrl != null) _openCheckout();
    _startPolling();
  }

  /// Ouvre la page de paiement hébergée dans le navigateur in-app
  /// (l'utilisateur revient dans l'app en la fermant).
  Future<void> _openCheckout() async {
    final url = _pendingPaymentUrl;
    if (url == null) return;
    final uri = Uri.tryParse(url);
    if (uri == null) return;
    try {
      await launchUrl(uri, mode: LaunchMode.inAppBrowserView);
    } catch (_) {
      try {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
      } catch (_) {}
    }
  }

  /// Interroge périodiquement le statut du paiement (~3 min max).
  /// La lecture synchronise aussi l'état avec AfriPaie côté backend.
  void _startPolling() {
    _pollTimer?.cancel();
    var attempts = 0;
    _pollTimer = Timer.periodic(const Duration(seconds: 4), (timer) async {
      if (!mounted || _pendingPaymentId == null) {
        timer.cancel();
        return;
      }
      if (++attempts > 45) {
        timer.cancel();
        if (mounted) setState(() => _pollTimedOut = true);
        return;
      }
      await _checkPaymentStatus();
    });
  }

  Future<void> _checkPaymentStatus() async {
    final id = _pendingPaymentId;
    if (id == null) return;
    try {
      final res = await _paymentsService.getStatus(id);
      if (!mounted) return;
      final st = (res['status'] ?? '').toString().toLowerCase();
      if (st == 'valide') {
        _pollTimer?.cancel();
        // Referme la vue navigateur du checkout si elle est encore ouverte :
        // la confirmation s'affiche directement dans l'application.
        unawaited(Future(() async {
          try {
            await closeInAppWebView();
          } catch (_) {}
        }));
        SubscriptionsService.clearSubscriptionsCache();
        AttestationsService.clearUserAttestationsCache();
        setState(() {
          _paymentPending = false;
          _pendingPaymentId = null;
          _pendingPaymentUrl = null;
          _pendingInstructions = null;
        });
        widget.onContinue();
      } else if (st == 'echoue' || st == 'rembourse') {
        _pollTimer?.cancel();
        setState(() {
          _paymentPending = false;
          _pendingPaymentId = null;
          _pendingPaymentUrl = null;
          _pendingInstructions = null;
          _error =
              'Le paiement a été refusé ou a échoué. Vous pouvez réessayer.';
        });
      }
    } catch (_) {
      // Erreur réseau ponctuelle : on réessaiera au prochain tick.
    }
  }

  /// L'utilisateur abandonne l'attente — l'opération reste ouverte chez
  /// l'agrégateur ; un nouveau « Payer maintenant » la reprendra.
  void _cancelPending() {
    _pollTimer?.cancel();
    setState(() {
      _paymentPending = false;
      _pendingPaymentId = null;
      _pendingPaymentUrl = null;
      _pendingInstructions = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final mq = MediaQuery.of(context);
    return Container(
      color: kMhContentBackground,
      child: SingleChildScrollView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: EdgeInsets.fromLTRB(20, 20, 20, mq.padding.bottom + mq.viewInsets.bottom + 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const MHSectionTitle(
              title: 'Récapitulatif de souscription',
              subtitle: 'Vérifiez votre sélection avant de payer.',
            ),
            const SizedBox(height: 16),
            _buildRecapCard(),
            // Résumé + Montant (comme web)
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: AppColors.surfaceCard,
                borderRadius: BorderRadius.circular(16),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.06),
                    blurRadius: 10,
                    offset: const Offset(0, 2),
                  ),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Décompte de la prime',
                    style: TextStyle(
                      fontSize: 14,
                      color: Color(0xFF64748B),
                    ),
                  ),
                  const SizedBox(height: 8),
                  if (widget.primeAssurance != null &&
                      widget.fraisServices != null &&
                      widget.fraisServices! > 0) ...[
                    _PaiementLigneMontant(
                      label: 'Prime Nette',
                      value: widget.primeAssurance!,
                    ),
                    const SizedBox(height: 6),
                    _PaiementLigneMontant(
                      label: 'Coût de Police',
                      value: widget.coutPolice ?? 0,
                    ),
                    const SizedBox(height: 6),
                    _PaiementLigneMontant(
                      label: 'Taxe',
                      value: widget.fraisServices!,
                    ),
                    const SizedBox(height: 6),
                    ..._taxRows(),
                    const SizedBox(height: 10),
                    const Divider(height: 1),
                    const SizedBox(height: 8),
                  ],
                  Text(
                    '${widget.montant.toStringAsFixed(0)} XAF',
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: AppColors.primary,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            if (_dossierState == 'in_review') _buildReviewNotice(),
            if (_dossierState == 'refused') _buildRefusedNotice(),
            if (_isVoyage && !_ekycIsVerified) _buildEkycNotice(),
            if (_dossierState == 'to_submit')
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                margin: const EdgeInsets.only(bottom: 12),
                decoration: BoxDecoration(
                  color: AppColors.surfaceCard,
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: const Color(0xFFE2E8F0)),
                ),
                child: CheckboxListTile(
                  value: _acceptConditions,
                  onChanged: (v) =>
                      setState(() => _acceptConditions = v ?? false),
                  contentPadding: EdgeInsets.zero,
                  controlAffinity: ListTileControlAffinity.leading,
                  activeColor: AppColors.primary,
                  title: const Text(
                    "J'ai lu et j'accepte les conditions générales et les exclusions.",
                    style: TextStyle(fontSize: 13, color: Color(0xFF1E293B)),
                  ),
                ),
              ),
            if (_dossierState == 'approved')
              // Mode de paiement (identique au web) — visible uniquement après approbation
              Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: AppColors.surfaceCard,
                borderRadius: BorderRadius.circular(16),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.06),
                    blurRadius: 10,
                    offset: const Offset(0, 2),
                  ),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Mode de paiement',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: const Color(0xFF1E293B),
                    ),
                  ),
                  const SizedBox(height: 12),
                  ..._paymentMethods.map((e) => RadioListTile<String>(
                    value: e.key,
                    groupValue: _selectedMethod,
                    onChanged: (v) => setState(() => _selectedMethod = v ?? e.key),
                    title: Text(e.value, style: const TextStyle(fontSize: 15)),
                    activeColor: AppColors.primary,
                  )),
                ],
              ),
            ),
            if (_paymentPending) _buildPendingPaymentCard(),
            if (_error != null) ...[
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: AppColors.danger.withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  _error!,
                  style: const TextStyle(color: AppColors.danger, fontSize: 13),
                ),
              ),
            ],
            const SizedBox(height: 24),
            SizedBox(
              width: double.infinity,
              height: 50,
              child: ElevatedButton(
                onPressed: _loading || _paymentPending
                    ? null
                    : (_dossierState == 'to_submit'
                        ? (_acceptConditions ? _submitDossier : null)
                        : _dossierState == 'approved' ? _payNow
                        : null),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.secondary,
                  foregroundColor: Colors.white,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12),
                  ),
                ),
                child: _loading
                    ? const SizedBox(
                        height: 24,
                        width: 24,
                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                      )
                    : Text(
                        _paymentPending
                            ? 'Paiement en cours…'
                            : (_dossierState == 'to_submit'
                                ? 'Soumettre le dossier'
                                : 'Payer maintenant'),
                      ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Carte « Paiement en cours » : le paiement externe (AfriPaie) attend la
  /// validation de l'utilisateur — push USSD sur son téléphone ou page de
  /// checkout ouverte dans le navigateur.
  Widget _buildPendingPaymentCard() {
    final isMobileMoney = _selectedMethod.startsWith('mobile_money');
    final defaultHint = isMobileMoney
        ? 'Une demande de paiement a été envoyée sur votre téléphone. '
            'Composez votre code secret Mobile Money pour valider.'
        : 'Finalisez le paiement dans la page sécurisée qui vient de '
            's\'ouvrir, puis revenez ici.';
    return Container(
      margin: const EdgeInsets.only(top: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFFEDE9FE),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.primary.withValues(alpha: 0.4)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2.5),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Paiement en cours de validation',
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    color: AppColors.primary,
                    fontSize: 14,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            _pendingInstructions ?? defaultHint,
            style: const TextStyle(fontSize: 13, color: Color(0xFF352A42)),
          ),
          const SizedBox(height: 4),
          Text(
            _pollTimedOut
                ? 'Le paiement prend plus de temps que prévu. Validez sur votre '
                    'téléphone puis touchez « Vérifier maintenant ».'
                : 'Cet écran se mettra à jour automatiquement dès que le '
                    'paiement sera confirmé.',
            style: const TextStyle(fontSize: 12, color: Color(0xFF64748B)),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              if (_pendingPaymentUrl != null)
                TextButton.icon(
                  onPressed: _openCheckout,
                  icon: const Icon(Icons.open_in_new, size: 18),
                  label: const Text('Page de paiement'),
                  style: TextButton.styleFrom(
                    foregroundColor: AppColors.primary,
                    padding: EdgeInsets.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                ),
              TextButton.icon(
                onPressed: _checkPaymentStatus,
                icon: const Icon(Icons.refresh, size: 18),
                label: const Text('Vérifier maintenant'),
                style: TextButton.styleFrom(
                  foregroundColor: AppColors.primary,
                  padding: EdgeInsets.zero,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
              ),
              const Spacer(),
              TextButton(
                onPressed: _cancelPending,
                style: TextButton.styleFrom(
                  foregroundColor: const Color(0xFF64748B),
                  padding: EdgeInsets.zero,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                child: const Text('Annuler'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  /// « Récapitulatif de souscription » (kit) : assureur/logo, destination,
  /// dates, assuré, montant.
  Widget _buildRecapCard() {
    final logo = widget.recapLogoUrl;
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.surfaceCard,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.06),
            blurRadius: 10,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              if (logo != null && logo.isNotEmpty)
                ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Image.network(
                    logo,
                    width: 52,
                    height: 52,
                    fit: BoxFit.contain,
                    errorBuilder: (_, __, ___) => _logoFallback(),
                  ),
                )
              else
                _logoFallback(),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      widget.recapAssureur ?? 'Assureur MHC',
                      style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: Color(0xFF352A42),
                      ),
                    ),
                    if (widget.recapProduit != null)
                      Text(
                        widget.recapProduit!,
                        style: const TextStyle(
                          fontSize: 12,
                          color: Color(0xFF64748B),
                        ),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                  ],
                ),
              ),
            ],
          ),
          const Divider(height: 24),
          _recapRow('Destination', widget.recapDestination),
          _recapRow('Dates', widget.recapDates),
          _recapRow('Bénéficiaire', widget.recapAssure),
          _recapRow(
            'Montant',
            '${widget.montant.toStringAsFixed(0)} XAF',
            valueBold: true,
          ),
        ],
      ),
    );
  }

  Widget _logoFallback() {
    return Container(
      width: 52,
      height: 52,
      decoration: BoxDecoration(
        color: const Color(0xFFEDE9FE),
        borderRadius: BorderRadius.circular(8),
      ),
      child: const Icon(Icons.shield_outlined, color: Color(0xFF4E267C)),
    );
  }

  Widget _recapRow(String label, String? value, {bool valueBold = false}) {
    if (value == null || value.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label,
              style: const TextStyle(fontSize: 12, color: Color(0xFF64748B))),
          const SizedBox(width: 12),
          Flexible(
            child: Text(
              value,
              textAlign: TextAlign.end,
              style: TextStyle(
                fontSize: 12,
                color: const Color(0xFF1E293B),
                fontWeight: valueBold ? FontWeight.bold : FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Carte vérification d'identité : visible tant qu'elle n'est pas validée.
  /// REJECTED/EXPIRED/absente → bouton pour (re)lancer le parcours eKYC ;
  /// REVIEW → simple attente ; en cours → possibilité de reprendre.
  Widget _buildEkycNotice() {
    final st = _ekycStatus;
    final inReview = st == 'REVIEW';
    final inProgress = st == 'CREATED' || st == 'IN_PROGRESS' || st == 'PROCESSING';
    final title = inReview
        ? 'Vérification d\'identité en cours d\'analyse'
        : inProgress
            ? 'Vérification d\'identité en cours'
            : (st == 'REJECTED' || st == 'EXPIRED')
                ? 'Vérification d\'identité échouée ou expirée'
                : 'Vérification d\'identité requise';
    final message = inReview
        ? 'Votre identité est en cours de revue par nos équipes. '
            'Vous pourrez payer dès qu\'elle sera validée.'
        : inProgress
            ? 'Votre vérification a été commencée mais n\'est pas terminée. '
                'Reprenez-la pour pouvoir payer.'
            : 'Le paiement exige une vérification d\'identité réussie. '
                'Quelques minutes suffisent : document, selfie et code de vérification.';
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: inReview ? const Color(0xFFFFF7ED) : const Color(0xFFEFF6FF),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: inReview ? const Color(0xFFFDBA74) : const Color(0xFF93C5FD),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                inReview ? Icons.hourglass_top : Icons.verified_user_outlined,
                color: inReview ? const Color(0xFFEA580C) : AppColors.primary,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  title,
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    color: inReview ? const Color(0xFF9A3412) : AppColors.primary,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            message,
            style: const TextStyle(fontSize: 13, color: Color(0xFF334155)),
          ),
          if (!inReview) ...[
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: () => context
                    .push('/ekyc-verification?subscription=${widget.subscriptionId}')
                    .then((_) => _syncDossierState()),
                icon: const Icon(Icons.verified_user_outlined, size: 18),
                label: Text(
                  inProgress
                      ? 'Reprendre la vérification'
                      : (st == 'REJECTED' || st == 'EXPIRED')
                          ? 'Recommencer la vérification'
                          : 'Vérifier mon identité',
                ),
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.primary,
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(10),
                  ),
                ),
              ),
            ),
          ] else ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () => _syncDossierState(showFeedback: true),
                icon: const Icon(Icons.refresh, size: 18),
                label: const Text('Actualiser le statut'),
                style: TextButton.styleFrom(
                  foregroundColor: const Color(0xFF9A3412),
                  padding: EdgeInsets.zero,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildReviewNotice() {
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFFFFF7ED),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFFFDBA74)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.hourglass_top, color: Color(0xFFEA580C)),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Dossier en cours de validation',
                  style: TextStyle(fontWeight: FontWeight.w700, color: Color(0xFF9A3412)),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          const Text(
            'Votre dossier a été soumis à une validation humaine — cela peut prendre '
            'plusieurs jours le temps de l\'enquête. Vous serez informé dès qu\'il '
            'est approuvé : le paiement sera alors disponible et vous pourrez '
            'reprendre ici.',
            style: TextStyle(fontSize: 13, color: Color(0xFF7C2D12)),
          ),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => _syncDossierState(showFeedback: true),
              icon: const Icon(Icons.refresh, size: 18),
              label: const Text('Vérifier le statut'),
              style: TextButton.styleFrom(
                foregroundColor: const Color(0xFF9A3412),
                padding: EdgeInsets.zero,
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
            ),
          ),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => _goHomeTab(1),
              icon: const Icon(Icons.history, size: 18),
              label: const Text('Voir dans l\'historique'),
              style: TextButton.styleFrom(
                foregroundColor: const Color(0xFF9A3412),
                padding: EdgeInsets.zero,
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
            ),
          ),
          if (_decisionReasons.isNotEmpty) ...[
            const SizedBox(height: 8),
            ..._decisionReasons.map((r) => Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text('• $r', style: const TextStyle(fontSize: 12, color: Color(0xFF7C2D12))),
                )),
          ],
          const SizedBox(height: 12),
          // Le dossier attend une validation humaine : l'utilisateur doit
          // pouvoir quitter le tunnel et revenir au tableau de bord.
          SizedBox(
            width: double.infinity,
            height: 46,
            child: ElevatedButton.icon(
              onPressed: () => _goHomeTab(0),
              icon: const Icon(Icons.home_rounded, size: 20),
              label: const Text('Retour à l\'accueil'),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.secondary,
                foregroundColor: Colors.white,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildRefusedNotice() {
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppColors.danger.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AppColors.danger.withValues(alpha: 0.4)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.cancel_outlined, color: AppColors.danger),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Dossier refusé',
                  style: TextStyle(fontWeight: FontWeight.w700, color: AppColors.danger),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          const Text(
            'Votre dossier ne peut pas donner lieu à une souscription. '
            'Contactez le service client pour plus d\'informations.',
            style: TextStyle(fontSize: 13, color: Color(0xFF7F1D1D)),
          ),
          if (_decisionReasons.isNotEmpty) ...[
            const SizedBox(height: 8),
            ..._decisionReasons.map((r) => Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text('• $r', style: const TextStyle(fontSize: 12, color: Color(0xFF7F1D1D))),
                )),
          ],
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            height: 46,
            child: ElevatedButton.icon(
              onPressed: () => _goHomeTab(0),
              icon: const Icon(Icons.home_rounded, size: 20),
              label: const Text('Retour à l\'accueil'),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.secondary,
                foregroundColor: Colors.white,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  List<Widget> _taxRows() {
    final rows = <Widget>[];
    if (widget.taxesTotal != null && widget.taxesTotal! > 0) {
      for (final t in widget.taxes ?? []) {
        final nom = t['nom']?.toString() ?? 'Taxe';
        final montant = (t['montant'] as num?)?.toDouble() ?? 0;
        if (montant > 0) {
          rows.add(_PaiementLigneMontant(label: 'Taxe additionnelle ($nom)', value: montant));
          rows.add(const SizedBox(height: 6));
        }
      }
    }
    return rows;
  }
}

class _PaiementLigneMontant extends StatelessWidget {
  const _PaiementLigneMontant({required this.label, required this.value});

  final String label;
  final double value;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(
          label,
          style: const TextStyle(fontSize: 13, color: Color(0xFF64748B)),
        ),
        Text(
          '${value.toStringAsFixed(0)} XAF',
          style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: Color(0xFF1E293B)),
        ),
      ],
    );
  }
}
