"""Bootstrap a trusted, already registered workspace administrator."""
import argparse

from app import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    args = parser.parse_args()
    with connect() as db:
        account = db.execute(
            "UPDATE users SET is_admin=true WHERE email=%s RETURNING email",
            (args.email.strip().lower(),),
        ).fetchone()
        if not account:
            parser.exit(1, "등록된 계정을 찾을 수 없습니다.\n")
        print(f"{account['email']} 계정에 전체 관리자 권한을 부여했습니다.")


if __name__ == "__main__":
    main()
