# Internal sign-in and directory integration

[한국어](internal-directory.ko.md) · [日本語](internal-directory.ja.md) · [Installation](install.md) · [REST and MCP](integrations.md)

Taskline can use an external identity provider for sign-in and an independent directory provider for the project member picker. These are separate integrations: an SSO login is matched to a directory entry by the exact canonical `issuer` and `subject`, never by email alone. Use HTTPS at the public origin and set `COOKIE_SECURE=true`. Restrict who may administer projects and protect identity provider credentials and database credentials.

## Configure sign-in

Set `TASKLINE_AUTH_MODE=oidc` for the built-in OpenID Connect authorization-code flow, and provide `TASKLINE_OIDC_ISSUER`, `TASKLINE_OIDC_CLIENT_ID`, `TASKLINE_OIDC_CLIENT_SECRET`, `TASKLINE_OIDC_REDIRECT_URI` and a random `TASKLINE_SSO_SESSION_SECRET` of at least 32 characters. Register the exact redirect URI, for example `https://tasks.example.com/api/auth/sso/callback`, with the identity provider. The OIDC ID token must include a stable subject, a name, and a verified email (`email_verified=true`). The built-in flow validates the issuer and uses state, nonce and PKCE.

`TASKLINE_AUTH_MODE=local` keeps local sign-in. For an organization-specific authentication system, `TASKLINE_AUTH_MODE=custom` loads `TASKLINE_CUSTOM_AUTH_MODULE`; it also needs `TASKLINE_OIDC_REDIRECT_URI` and `TASKLINE_SSO_SESSION_SECRET`. The module exposes `create_provider()`; its async `start(request, redirect_uri, state, nonce)` returns a redirect URL, and async `callback(request, redirect_uri, state, nonce)` returns `{issuer, subject, name, email}`. The adapter must validate the identity, its protocol and authorization code; implement it only for an identity service you trust.

SSO does not automatically link an existing local account by email. After verifying the person and the issuer/subject out of band, an operator can run the explicit `python link_identity.py --user-id 123 --issuer ... --subject ...` command from `backend/` with the deployment's database configuration. Verify the identity first: linking grants that identity access to the existing account.

## Directory provider contract

With no `TASKLINE_DIRECTORY_PROVIDER`, the picker searches registered Taskline accounts. A custom provider is selected by `TASKLINE_DIRECTORY_PROVIDER=module:factory`; the module must be importable by the API process. The factory returns an object with synchronous methods:

- `search(db, *, query, department, cursor)` returns `{people: [{key, name, email}], departments: [{key, name}], next_cursor}`. `email` can be null in the list. `next_cursor` is a string or null. Return only the immediate child departments of the selected `department` (or root departments when it is null); the picker maintains the breadcrumb and retains the selected department and query while paging. Treat opaque keys and cursors as untrusted input.
- `resolve(db, *, key)` returns `{issuer, subject, name, email}` or `None`. Here email is required. Re-resolve the key against the authoritative directory; never trust a name, email, issuer or subject supplied by the browser. The issuer and subject must be the same stable values returned by SSO. Handle directory authorization, TLS and errors in the adapter.

Only a project manager can search and assign. The member endpoint accepts either `email` for an existing account or `directory_key`, with a project `role` of `admin` or `developer`; do not send both. Resolving a directory identity can create a Taskline account before its first login. Missing or changed directory entries are checked again when assigning. Existing Taskline project authorization remains in force.

## Run the example provider

[`examples/internal-directory`](../examples/internal-directory/) contains a small JSON-backed adapter and fictional data. It demonstrates the contract; it is not a production identity source and does not authenticate users. Replace it with an adapter to your organization's trusted, access-controlled directory. Do not put real personal data or credentials in the repository.

For a non-container development API, first follow [the non-container installation steps](install.md#run-locally-without-containers) and configure PostgreSQL. From the repository root, copy and edit the sample data outside the repository, then start the API with these additional environment variables (use the exact issuer and subject values from your identity system):

```sh
cp examples/internal-directory/people.example.json /tmp/taskline-directory.json
export TASKLINE_DIRECTORY_PROVIDER=sample_directory:create_provider
export TASKLINE_SAMPLE_DIRECTORY_FILE=/tmp/taskline-directory.json
export PYTHONPATH="$PWD/examples/internal-directory:$PWD/backend${PYTHONPATH:+:$PYTHONPATH}"
.venv/bin/uvicorn app:app --app-dir backend --host 127.0.0.1 --port 8000
```

For Compose, create the following **local** `compose.internal.yaml` in the repository root. It only extends the API service and mounts the example module and fictional data read-only. The API image runs as an unprivileged user, so both files must be readable by that user. Replace the sample data and provider for a real deployment.

```yaml
services:
  api:
    environment:
      TASKLINE_DIRECTORY_PROVIDER: sample_directory:create_provider
      TASKLINE_SAMPLE_DIRECTORY_FILE: /opt/taskline-directory/people.json
      PYTHONPATH: /opt/taskline-directory
    volumes:
      - ./examples/internal-directory/sample_directory.py:/opt/taskline-directory/sample_directory.py:ro
      - ./examples/internal-directory/people.example.json:/opt/taskline-directory/people.json:ro
```

Start or recreate the API with the overlay:

```sh
docker compose -f compose.yaml -f compose.internal.yaml up --build -d
```

A host-only path in `.env` is not automatically visible in a container. Keep provider secrets in an appropriately protected environment file or secret store. Follow [installation](install.md) for the bundled database; for an existing PostgreSQL server replace `compose.yaml` in the command with `compose.external.yaml` and run `migrate.py` as directed before starting. The external Compose `DATABASE_URL` must be provided to Compose itself, not only in a separate `TASKLINE_ENV_FILE`.

Run the adapter checks from the repository root after installing backend dependencies:

```sh
.venv/bin/python examples/internal-directory/test_sample_directory.py -v
```

To check the deployed integration, sign in as a project administrator and open the project member settings. Search for an example name, filter by department and assign a result. Alternatively, use an administrator's API token and the actual project ID:

```sh
read -rsp 'Taskline API token: ' TASKLINE_API_TOKEN; printf '\n'
TASKLINE_URL=https://tasks.example.com
curl -fsS -G -H "Authorization: Bearer $TASKLINE_API_TOKEN" \
  --data-urlencode 'q=Avery' "$TASKLINE_URL/api/projects/1/directory"
```

Confirm that the returned key identifies the expected person, then verify assignment and sign-in with a test account. Confirm a non-manager cannot search the directory, a removed key cannot be assigned, and the identity's issuer and subject match the SSO provider. Clear the test token and remove example accounts when finished. Do not log credentials, tokens or directory responses containing personal data.
