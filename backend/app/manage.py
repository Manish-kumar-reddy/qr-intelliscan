"""Administrative CLI.

  python -m app.manage create-admin <username> "<Full Name>"
  python -m app.manage reset-password <username>
  python -m app.manage list-users
  python -m app.manage apply-company-profile [profile.json] [--yes]
      Shows how the company profile would change (dry run), and with --yes replaces it with the verified profile
      (default: app/assets/brand/company_profile.json). Back up the database first. Recorded in the audit log.
"""
from __future__ import annotations

import getpass
import sys

from sqlalchemy import select

from .database import SessionLocal, create_schema
from .models import User
from .security import hash_password


def _password() -> str:
    while True:
        p1 = getpass.getpass("New password (min 12 chars): ")
        if len(p1) < 12 or p1.isalpha() or p1.isdigit() or p1 == "Demo12345":
            print("Use at least 12 characters mixing letters and numbers.")
            continue
        if p1 == getpass.getpass("Repeat password: "):
            return p1
        print("Passwords do not match.")


def apply_company_profile(db, paths: list[str], confirm: bool) -> None:
    import json
    from pathlib import Path

    from .routers.company import diff
    from .services.company import company_state, get_company, load_profile_file, persist
    from .utils import audit

    profile = load_profile_file(Path(paths[0]) if paths else None)
    c = get_company(db)
    before = company_state(c)
    # Every editable field is replaced, so values that the verified profile leaves empty (e.g. a dummy phone
    # number) are cleared rather than kept.
    target = {**{k: None for k in before}, "branches": [], "services": [], "hiring": [], "products": [],
              "social_links": [], "show_headcount_public": False, "public_sections": {}, **profile}
    persist(c, target, images=True)
    changes = diff(before, company_state(c))
    for k, v in changes.items():
        print(f"- {k}:\n    before: {json.dumps(v['before'], ensure_ascii=False)[:300]}\n"
              f"    after:  {json.dumps(v['after'], ensure_ascii=False)[:300]}")
    if not changes:
        print("The company profile already matches. Nothing to do.")
        db.rollback()
        return
    if not confirm:
        db.rollback()
        print(f"\n{len(changes)} field(s) would change. Run again with --yes to apply.")
        return
    audit(db, None, "company.profile_applied", f"Applied the verified company profile ({', '.join(changes)})"[:300],
          entity_type="company", entity_id=1, details={"changes": changes, "source": str(paths[0] if paths else
                                                                                         "bundled profile")})
    db.commit()
    print(f"\nApplied: {len(changes)} field(s) changed. Existing QR codes keep working and show the new details.")


def main(argv: list[str]) -> None:
    create_schema()
    if not argv:
        print(__doc__)
        return
    cmd, *args = argv
    with SessionLocal() as db:
        if cmd == "list-users":
            for u in db.scalars(select(User).order_by(User.role, User.username)):
                print(f"{u.username:20} {u.role:9} {'active' if u.is_active else 'inactive':9} {u.full_name}")
        elif cmd == "create-admin" and len(args) == 2:
            if db.scalar(select(User).where(User.username == args[0])):
                sys.exit("User already exists.")
            db.add(User(username=args[0], full_name=args[1], role="admin", password_hash=hash_password(_password())))
            db.commit()
            print("Admin created.")
        elif cmd == "reset-password" and len(args) == 1:
            u = db.scalar(select(User).where(User.username == args[0]))
            if not u:
                sys.exit("User not found.")
            u.password_hash = hash_password(_password())
            db.commit()
            print("Password updated.")
        elif cmd == "apply-company-profile":
            apply_company_profile(db, [a for a in args if a != "--yes"], "--yes" in args)
        else:
            print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
