import 'package:flutter_test/flutter_test.dart';

import 'package:mobility_health_mobile/models/user.dart';
import 'package:mobility_health_mobile/providers/branding_provider.dart';

UserModel _user() => UserModel(
      id: 1,
      email: 'a@b.c',
      username: 'u',
      isActive: true,
      role: 'user',
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('BrandingProvider — nom applicatif', () {
    test('sans courtier : « MyMHC »', () async {
      final b = BrandingProvider(courtierFetcher: () async => null);
      expect(b.displayName, 'MyMHC');
      b.onUserChanged(_user());
      await Future.delayed(const Duration(milliseconds: 10));
      expect(b.displayName, 'MyMHC');
    });

    test('courtier résolu : « MyMHC - MM3 »', () async {
      final b = BrandingProvider(
          courtierFetcher: () async => {'nom': 'MM3'});
      b.onUserChanged(_user());
      await Future.delayed(const Duration(milliseconds: 10));
      expect(b.courtierNom, 'MM3');
      expect(b.displayName, 'MyMHC - MM3');
    });

    test('réinitialisé à la déconnexion', () async {
      final b = BrandingProvider(
          courtierFetcher: () async => {'nom': 'IT-Med'});
      b.onUserChanged(_user());
      await Future.delayed(const Duration(milliseconds: 10));
      expect(b.displayName, 'MyMHC - IT-Med');
      b.onUserChanged(null);
      expect(b.displayName, 'MyMHC');
      expect(b.courtierNom, isNull);
    });

    test('nom vide : repli « MyMHC »', () async {
      final b = BrandingProvider(
          courtierFetcher: () async => {'nom': '  '});
      b.onUserChanged(_user());
      await Future.delayed(const Duration(milliseconds: 10));
      expect(b.displayName, 'MyMHC');
    });
  });
}
