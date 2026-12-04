"""Link an existing Taskline user to a verified external issuer and subject."""
import argparse

from fastapi import HTTPException

from app import connect
from identities import link_identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--subject", required=True)
    args = parser.parse_args()
    try:
        with connect() as db:
            link_identity(db, args.issuer, args.subject, args.user_id)
    except HTTPException as error:
        parser.exit(1, error.detail + "\n")
    print(f"Identity linked to Taskline user {args.user_id}.")


if __name__ == "__main__":
    main()
