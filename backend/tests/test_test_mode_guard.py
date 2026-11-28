"""Tests pour la garde SD_TEST_MODE — isolation test/prod.

Chaque test utilise un sous-processus pour éviter le cache d'import
de security.py (qui se charge au premier import avec les valeurs
d'environnement courantes).
"""

import subprocess
import sys

PYTHON = sys.executable


def _run(code: str, timeout: int = 30) -> subprocess.CompletedProcess:
    """Exécute *code* dans un sous-processus Python isolé."""
    return subprocess.run(
        [PYTHON, "-c", code],
        capture_output=True, text=True, timeout=timeout,
    )


class TestTestModeGuard:
    """SD_TEST_MODE refuse SD_PRODUCTION et SD_BCRYPT_ROUNDS/SD_ARGON2_*
    sont inactifs sans SD_TEST_MODE=1.
    """

    def test_bcrypt_rounds_ignored_without_test_mode(self):
        """SD_BCRYPT_ROUNDS=4 sans SD_TEST_MODE doit rester à 12."""
        result = _run(
            """
import os, sys
os.environ.pop('SD_TEST_MODE', None)
os.environ['SD_BCRYPT_ROUNDS'] = '4'
# Nettoyer le cache
for mod in list(sys.modules):
    if 'security' in mod or 'config' in mod:
        del sys.modules[mod]
# Le module se charge avec SD_TEST_MODE non défini
from app.core.security import hash_password, _test_mode
assert _test_mode() is False
h = hash_password('test-password')
# bcrypt hash format : $2b$<coût_2chiffres>$...  → coût toujours sur 2 chiffres
cost = h.split('$')[2]
assert cost == '12', f"Coût bcrypt={cost}, attendu 12"
"""
        )
        assert result.returncode == 0, (
            f"SD_BCRYPT_ROUNDS=4 a affecté le hash sans SD_TEST_MODE.\n"
            f"stderr: {result.stderr}"
        )

    def test_argon2_time_cost_ignored_without_test_mode(self):
        """SD_ARGON2_TIME_COST=1 sans SD_TEST_MODE doit rester à 3."""
        result = _run(
            """
import os, sys
os.environ.pop('SD_TEST_MODE', None)
os.environ['SD_ARGON2_TIME_COST'] = '1'
for mod in list(sys.modules):
    if 'security' in mod or 'config' in mod:
        del sys.modules[mod]
from app.core.security import _test_mode, _ph
assert _test_mode() is False
h = _ph.hash('test')
# Argon2 hash : $argon2id$v=19$m=65536,t=3,p=1$...
assert 't=3,' in h, f"Time cost argon2={h}, attendu t=3"
"""
        )
        assert result.returncode == 0, (
            f"SD_ARGON2_TIME_COST=1 a affecté le hash sans SD_TEST_MODE.\n"
            f"stderr: {result.stderr}"
        )

    def test_argon2_memory_cost_ignored_without_test_mode(self):
        """SD_ARGON2_MEMORY_COST=4096 sans SD_TEST_MODE doit rester à 65536."""
        result = _run(
            """
import os, sys
os.environ.pop('SD_TEST_MODE', None)
os.environ['SD_ARGON2_MEMORY_COST'] = '4096'
for mod in list(sys.modules):
    if 'security' in mod or 'config' in mod:
        del sys.modules[mod]
from app.core.security import _test_mode, _ph
assert _test_mode() is False
h = _ph.hash('test')
assert 'm=65536,' in h, f"Memory cost argon2={h}, attendu m=65536"
"""
        )
        assert result.returncode == 0, (
            f"SD_ARGON2_MEMORY_COST=4096 a affecté le hash sans SD_TEST_MODE.\n"
            f"stderr: {result.stderr}"
        )

    def test_test_mode_true_allows_custom_bcrypt_cost(self):
        """Avec SD_TEST_MODE=1, SD_BCRYPT_ROUNDS=4 doit produire des hash à coût 4."""
        result = _run(
            """
import os, sys
os.environ['SD_TEST_MODE'] = '1'
os.environ['SD_BCRYPT_ROUNDS'] = '4'
for mod in list(sys.modules):
    if 'security' in mod or 'config' in mod:
        del sys.modules[mod]
from app.core.security import hash_password, _test_mode
assert _test_mode() is True
h = hash_password('test-password')
cost = h.split('$')[2]
# bcrypt encode le coût sur 2 chiffres : 4 → '04'
assert cost in ('4', '04'), f"Coût bcrypt={cost}, attendu 4"
"""
        )
        assert result.returncode == 0, (
            f"SD_BCRYPT_ROUNDS=4 n'a pas fonctionné en mode test.\n"
            f"stderr: {result.stderr}"
        )

    def test_config_assert_test_mode_not_in_production(self):
        """assert_test_mode_not_in_production lève si SD_TEST_MODE=1 + SD_PRODUCTION=1."""
        result = _run(
            """
import os, sys
os.environ['SD_TEST_MODE'] = '1'
os.environ['SD_PRODUCTION'] = '1'
from app.core.config import assert_test_mode_not_in_production
try:
    assert_test_mode_not_in_production()
    assert False, "Aucune exception levée"
except RuntimeError as e:
    assert 'incompatibles' in str(e), f"Message d'erreur inattendu : {e}"
"""
        )
        assert result.returncode == 0, (
            f"assert_test_mode_not_in_production n'a pas levé.\n"
            f"stderr: {result.stderr}"
        )

    def test_config_assert_test_mode_no_prod_ok(self):
        """Sans SD_PRODUCTION, SD_TEST_MODE=1 est OK."""
        result = _run(
            """
import os, sys
os.environ['SD_TEST_MODE'] = '1'
os.environ.pop('SD_PRODUCTION', None)
from app.core.config import assert_test_mode_not_in_production
assert_test_mode_not_in_production()
"""
        )
        assert result.returncode == 0, (
            f"assert_test_mode_not_in_production a levé en mode test sans prod.\n"
            f"stderr: {result.stderr}"
        )

    def test_config_assert_test_mode_default_ok(self):
        """Sans SD_TEST_MODE, assert_test_mode_not_in_production ne fait rien."""
        result = _run(
            """
import os, sys
os.environ.pop('SD_TEST_MODE', None)
os.environ.pop('SD_PRODUCTION', None)
from app.core.config import assert_test_mode_not_in_production
assert_test_mode_not_in_production()
"""
        )
        assert result.returncode == 0, (
            f"assert_test_mode_not_in_production a levé en production.\n"
            f"stderr: {result.stderr}"
        )
