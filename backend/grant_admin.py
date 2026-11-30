"""Bootstrap a trusted, already registered workspace administrator."""
import argparse
import os

from locale_messages import language, translate

from app import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    args = parser.parse_args()
    locale = next((os.environ[key] for key in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(key)), "en")
    lang = language(locale.replace("_", "-").split(".")[0])
    with connect() as db:
        account = db.execute(
            "UPDATE users SET is_admin=true WHERE email=%s RETURNING email",
            (args.email.strip().lower(),),
        ).fetchone()
        if not account:
            parser.exit(1, translate("The registered account was not found.", lang) + "\n")
        if lang == "ko":
            print(f"{account['email']} 계정에 전체 관리자 권한을 부여했습니다.")
        elif lang == "ja":
            print(f"{account['email']} にシステム管理者権限を付与しました。")
        else:
            print(f"Granted system administrator access to {account['email']}.")


if __name__ == "__main__":
    main()
