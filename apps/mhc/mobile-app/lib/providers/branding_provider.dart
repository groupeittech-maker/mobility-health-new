import 'package:flutter/foundation.dart';

import '../models/user.dart';
import '../services/api_services.dart';

/// Nom commercial de l'application : « MyMHC » + nom du courtier du pays de
/// résidence du bénéficiaire connecté (un courtier par pays — ex. « MyMHC - MM3 »).
/// Résolu via GET /courtiers/by-country après connexion ; repli « MyMHC ».
class BrandingProvider extends ChangeNotifier {
  BrandingProvider({Future<Map<String, dynamic>?> Function()? courtierFetcher})
      : _fetchCourtier = courtierFetcher ??
            (() => CourtiersService().getCourtierByCountry());

  final Future<Map<String, dynamic>?> Function() _fetchCourtier;

  String? _courtierNom;
  bool _loaded = false;
  bool _loading = false;

  String? get courtierNom => _courtierNom;

  /// Nom d'affichage complet : « MyMHC » ou « MyMHC - <courtier> ».
  String get displayName =>
      _courtierNom == null ? 'MyMHC' : 'MyMHC - $_courtierNom';

  /// Appelé à chaque changement d'utilisateur connecté (proxy provider) :
  /// charge le courtier du pays de résidence, ou réinitialise à la déconnexion.
  void onUserChanged(UserModel? user) {
    if (user == null) {
      if (_courtierNom != null || _loaded) {
        _courtierNom = null;
        _loaded = false;
        notifyListeners();
      }
      return;
    }
    ensureLoaded();
  }

  Future<void> ensureLoaded() async {
    if (_loaded || _loading) return;
    _loading = true;
    try {
      final data = await _fetchCourtier();
      final nom = data?['nom']?.toString().trim();
      _courtierNom = (nom != null && nom.isNotEmpty) ? nom : null;
      _loaded = true;
      notifyListeners();
    } catch (_) {
      // Échec réseau : nouvelle tentative à la prochaine ouverture.
    } finally {
      _loading = false;
    }
  }
}
