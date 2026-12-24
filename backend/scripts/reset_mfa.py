#!/usr/bin/env python3
"""Retire le MFA d'un compte, depuis le serveur.

Dernier recours : le seul administrateur a perdu son téléphone ET ses codes de
secours. Le mot de passe ne change pas ; les sessions ouvertes sont fermées et
le MFA devra être réactivé à la prochaine connexion (compte privilégié).

    docker compose exec backend python scripts/reset_mfa.py admin@exemple.lu
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2

    from app.core.database import SessionLocal
    from app.core.mfa_backup import reset_mfa
    from app.core.security import normalize_email
    from app.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == normalize_email(argv[0])).first()
        if user is None:
            print(f"Aucun compte avec l'adresse {argv[0]}")
            return 1
        if not user.totp_enabled:
            print(f"Le MFA n'est pas activé sur le compte {user.email} : rien à faire")
            return 0
        reset_mfa(user, db)
        db.commit()
        print(f"MFA retiré du compte {user.email}. Il devra être réactivé à la prochaine connexion.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
