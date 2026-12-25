---
title: Install on a Linux server
description: Install a released Fact Spreader instance on a Linux server with Docker Compose, HTTPS and the first-run setup wizard.
---

This page installs a released Fact Spreader instance on a Linux server. It runs the same
Compose stack as a development machine, but with a public address (a domain name or an IP
address), a real TLS certificate and a pinned release instead of a local build.

The operating-system commands below are for Debian and Ubuntu. The Docker and Compose
commands are the same on other Linux distributions.

## Before you start

- An x86-64 (`amd64`) Linux server; the published images are built for that architecture. A
  small corpus runs on 2 vCPU and 4 GB RAM; add RAM and disk as the corpus grows.
- A DNS name whose `A` record (and `AAAA` record, if you use IPv6) points at the server.
  Create the record before the first start: Caddy requests the certificate when it starts.
  A DNS name is recommended: it gives a longer-lived certificate and survives a change of
  the server's address. An IP-only setup is possible; a public IP needs the short-lived
  ACME profile, and a private IP makes browsers warn. See
  [Without a domain name](#without-a-domain-name).
- Ports 80 and 443 reachable from the internet, and no other web server using them. Port 80
  is used for the redirect to HTTPS and for certificate validation.
- Outbound HTTPS from the server to your chat model provider.
- An OpenAI-compatible chat endpoint and an OpenAI-compatible embedding endpoint. The stack
  does not include a model provider. The embedding endpoint can be hosted or local; if a
  local service runs on the same host, make it reachable from the Docker containers, not
  only from the host's loopback interface.
- A correct system clock. TOTP enrolment fails when the server clock is off; check it with
  `timedatectl`.

## Install Docker

Use Docker's convenience script, then enable the service and give your account access to
the Docker socket:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git make
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Log out and back in so the group change applies, then check both commands:

```bash
docker version
docker compose version
```

The Compose override below uses `!override`, which needs Compose 2.24.4 or newer. If your
distribution ships an older plugin, upgrade it before you continue.

## Get the release

Install into `/opt/fact-spreader` and check out a release tag, not `main`:

```bash
sudo mkdir -p /opt/fact-spreader
sudo chown "$USER":"$USER" /opt/fact-spreader
git clone https://github.com/caboe/fact-spreader-server.git /opt/fact-spreader
cd /opt/fact-spreader
git checkout v0.13.0
```

Replace `0.13.0` with the release you deploy. The checkout's `VERSION` must match the tag.

The application images are published to GHCR. If the packages are private, log in first
with a token that has `read:packages`:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-user> --password-stdin
```

## Create the environment file

```bash
cd /opt/fact-spreader
cp .env.example .env
chmod 600 .env
```

Generate the secrets and paste them into `.env`:

```bash
python3 - <<'PY'
import secrets
for name in (
    "APP_SECRET_KEY",
    "POSTGRES_PASSWORD",
    "LIGHTRAG_DB_PASSWORD",
    "LIGHTRAG_API_KEY",
    "LIGHTRAG_TOKEN_SECRET",
    "INTERNAL_LLM_KEY",
    "LIGHTRAG_INTERNAL_KEY",
    "SETUP_TOKEN",
):
    print(f"{name}={secrets.token_urlsafe(48)}")
PY
```

Set these values in `.env`:

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production`; this marks the session cookie `Secure` |
| `PUBLIC_BASE_URL` | `https://facts.example.org`, with your hostname or IP address |
| `APP_VERSION` | the release you deploy, for example `0.13.0`; add this line |
| `APP_SECRET_KEY` | a generated secret |
| `POSTGRES_PASSWORD`, `LIGHTRAG_DB_PASSWORD` | generated secrets, different from each other |
| `LIGHTRAG_API_KEY`, `INTERNAL_LLM_KEY`, `LIGHTRAG_INTERNAL_KEY` | generated secrets, all different |
| `LIGHTRAG_AUTH_ACCOUNTS` | `operator:` plus a generated secret; LightRAG runs with authentication enabled. Never leave it empty |
| `LIGHTRAG_TOKEN_SECRET` | a generated secret; LightRAG signs its session tokens with it |
| `SETUP_TOKEN` | a generated secret; you enter it in the setup wizard |
| `MONTHLY_BUDGET_USD` | the instance budget you want to allow |

LightRAG's port 9621 is not published; the backend and worker reach it over the internal
Compose network. An empty `LIGHTRAG_AUTH_ACCOUNTS` or the stock `TOKEN_SECRET` makes
LightRAG report `auth_mode=disabled` and issue guest tokens, so both values are required.

Set `APP_SECRET_KEY` once and keep it. It encrypts the provider keys stored in the
database; changing it later makes those keys unreadable. The value shipped in the template
is a placeholder and the backend refuses it at startup, so a copied `.env` does not start a
working instance until you replace it. `APP_ENV=development` is only for the local plain-http
editing loop: it turns the `Secure` session-cookie flag off, and it is the only mode that
accepts the bundled default key.

The provider keys in `.env.example` (`DEEPSEEK_API_KEY`, `OPENROUTER_API_KEY`, and the
`PROVIDER_*` values) are for the `make bootstrap` path. The setup wizard stores provider
keys encrypted in the database, so you normally configure providers in the wizard instead.

## Configure the public edge

The shipped Caddyfile is a development edge: it serves `localhost` with an internal
certificate and the stack publishes it on `127.0.0.1:8443`. For production, change the site
address and publish the standard HTTP ports.

Copy the shipped Caddyfile out of the checkout (the directory you cloned, `/opt/fact-spreader`
if you followed the commands above), so updates can replace the checkout without touching
your configuration:

```bash
sudo mkdir -p /etc/fact-spreader
sudo cp deploy/caddy/Caddyfile /etc/fact-spreader/Caddyfile
sudo chown "$USER":"$USER" /etc/fact-spreader/Caddyfile
```

Open `/etc/fact-spreader/Caddyfile` and make three changes.

1. Add an email address to the global options block. Caddy uses it for certificate
   notifications:

   ```text
   {
   	admin off
   	email admin@example.org
   }
   ```

2. Replace the `localhost:443` site address with your hostname (or IP address), and remove
   the `tls internal` line. Leave every handler in the block unchanged:

   ```text
   # before
   localhost:443 {
   	tls internal
   ```

   ```text
   # after
   facts.example.org {
   ```

   Caddy obtains and renews a Let's Encrypt certificate for that name automatically.

3. Add a small localhost block at the end, after the main block. The shipped container
   healthcheck requests `https://localhost:443/healthz`; without this block the request
   matches no site and the edge reports unhealthy.

   ```text
   localhost:443 {
   	tls internal
   	respond /healthz 200
   }
   ```

   The public hostname still serves the real `/healthz` through the backend.

### Without a domain name

Caddy accepts an IP address as a site address. The Caddyfile is a line-based configuration,
not JSON, and a bare IP is valid. Replace only the site address:

```text
# before
facts.example.org {

# after
203.0.113.10 {
```

The application itself has no hostname requirement: it uses relative URLs, the session
cookie has no `Domain` attribute, and the API is called on the same origin, so checks and
the admin pages work over an IP. The certificate is the part that depends on the address.

**A public IP address.** Let's Encrypt issues certificates for IP addresses only under its
[shortlived profile](https://letsencrypt.org/docs/profiles/#shortlived), and Caddy does not
select that profile automatically. Add a `tls` block to the IP site:

```text
203.0.113.10 {
	tls {
		issuer acme {
			profile shortlived
		}
	}
	encode zstd gzip
	# the same handlers as the hostname block
}
```

That certificate is valid for about six days, and Caddy renews it in the background. Keep
ports 80 and 443 reachable, keep the `caddy-data` volume, and do not leave the edge stopped
long enough for the certificate to expire. The IP is a valid Caddyfile site address; no
domain name and no JSON configuration are involved.

**A private IP address.** For a private or loopback address (for example `10.x`,
`172.16-31.x`, `192.168.x` or `127.x`), Caddy uses its internal CA and every browser shows
a certificate warning. That is workable for a LAN instance if you install Caddy's root
certificate on every client:

```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
```

A public IP that cannot complete the ACME challenge does not fall back to the internal CA;
fix ports 80 and 443 or the `shortlived` block instead. For a publicly reachable instance,
use a DNS name or the shortlived profile. A warning is not only cosmetic: the browser
extension and the PWA also need a trusted certificate, so do not rely on users clicking
through it.

If you use an IP:

1. Put the IP address in the site block, as above. Do not add a scheme or a port.
2. Set `PUBLIC_BASE_URL=https://203.0.113.10` in `.env`.
3. Keep the `localhost:443` healthcheck block.
4. Open `https://203.0.113.10/setup`.

The Caddyfile is baked into the edge image and mounted into the container from
`/etc/fact-spreader/Caddyfile`. Mounting it means you can edit the configuration on the
server without rebuilding the released image.

Create `docker-compose.override.yml` in the root of the checkout — the directory you
cloned in [Get the release](#get-the-release), `/opt/fact-spreader` if you followed the
commands above. Compose merges a file with that name automatically when you run
`docker compose` from that directory:

```bash
cat > docker-compose.override.yml <<'YAML'
services:
  caddy:
    ports: !override
      - "80:80"
      - "443:443"
    volumes:
      - /etc/fact-spreader/Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy-data:/data
      - caddy-config:/config

volumes:
  caddy-data:
  caddy-config:
YAML
```

The two named volumes keep certificates and Caddy state across container replacement. Keep
this file on the server and out of Git. On Fedora or RHEL with SELinux enabled, add `,Z` to
the Caddyfile mount (`/etc/fact-spreader/Caddyfile:/etc/caddy/Caddyfile:ro,Z`).

The shipped `docker-compose.yml` already mounts both volumes on the edge service; naming
them in the override as well keeps this file self-contained. Compose merges the volume
lists by target path, so the Caddyfile mount above is still added.

Outside the server, only ports 80 and 443 are reachable. Postgres, Redis, the backend and
LightRAG stay bound to the host's loopback interface, and the edge returns `404` for
`/internal/*` and `/metrics`. Do not change those bindings to `0.0.0.0`.

If the server has a firewall, allow SSH and the two web ports, and keep the internal ports
closed:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker publishes container ports directly, so the firewall is not what keeps the internal
services private; their `127.0.0.1` bindings in Compose are.

A cloud firewall can also filter **outbound** traffic. Hetzner Cloud, for example, allows
all outbound traffic only while its outbound rule list is empty; as soon as one outbound
rule exists, every other new outbound connection is dropped. The stack needs these rules:

| Direction | Protocol | Port | Why |
| --- | --- | --- | --- |
| Inbound | TCP | 22 | SSH; restrict the source to your admin addresses when possible |
| Inbound | TCP | 80 | ACME HTTP-01 challenge and the redirect to HTTPS |
| Inbound | TCP | 443 | the application, API and bundled handbook |
| Inbound | UDP | 443 | optional HTTP/3; clients fall back to TCP when it is closed |
| Inbound | ICMP | — | path MTU discovery and diagnostics |
| Outbound | TCP | 80 | package repositories and certificate status |
| Outbound | TCP | 443 | GHCR, Docker Hub, model providers and the ACME API |
| Outbound | UDP and TCP | 53 | DNS for the host and the containers |
| Outbound | UDP | 123 | NTP; TOTP and TLS need the correct clock |

Do not open 5432, 6379, 8000 or 8443 from the internet. The Compose stack binds them to
loopback, and ports 80 and 443 are the only public entry points. LightRAG has no host
port; it is reachable only from the backend and worker over the internal Compose network. Cloud firewalls are
stateful, so replies to an allowed connection need no separate rule; the rules above apply
to new connections only.

## Start the stack

```bash
cd /opt/fact-spreader
docker compose config --quiet
docker compose pull
docker compose up -d --no-build
docker compose ps
```

`APP_VERSION` in `.env` selects the release. `--no-build` makes the start fail instead of
silently building local code if an image is missing.

The backend entrypoint applies the database migrations on start. The first certificate
request can take a minute. Check the instance:

```bash
curl -fsS https://facts.example.org/healthz
curl -fsS https://facts.example.org/readyz
docker compose logs -f --tail=100 caddy backend
```

`/healthz` reports the running version. `/readyz` succeeds only when the dependencies are
ready.

## Complete the setup wizard

Open `https://facts.example.org/setup` and enter the `SETUP_TOKEN` from `.env`. The wizard
walks through:

1. the admin account,
2. TOTP enrolment,
3. organization name, contact, instance budget, the **minimum source grade** for a
   verdict (`B` by default; see [Verdicts](../../verdicts/#the-gate)) and the
   **direct indexing** mode (off by default; see below),
4. the provider test, once with use `chat` and once with use `embedding`; the step stays
   open until both have answered, and one provider may be tested once per use,
5. model assignments: the embedding model must pass the embedding test first, which sends two
   synthetic sentences and checks that the vector has `EMBEDDING_DIM` dimensions,
6. a moderation test.

**Direct indexing** is off. The checkbox in the organization step allows trusted accounts to
approve their own clean, licensed uploads without an editorial click; it does not enable any
account by itself. After setup, turn on the instance mode under **Admin → Settings** and
enable named accounts under **Admin → Users**. Four-eyes review suspends the mode while it
is on. The two keys, the warning allowlist and the editorial consequences are described in
[The editorial queue](../editorial/#direct-indexing).

Until setup is complete, the API refuses checks, research, chat, document submission and
editorial actions with `503 setup_required`, and the web application sends the administrator
to the wizard. The wizard is the supported first-run path. It refuses to run again once setup is complete,
so the setup token cannot be used to claim the instance later. After the admin has confirmed
TOTP, `/setup` is administrator-only: sign in as the admin to continue, and a visitor without
`config:manage` sees no wizard content.

Until the setup is complete, the progress pills move to any finished step and to the next open
one, and each configurable step has a back link. A saved provider fills its form again, so you do
not retype the URL or the key; a test without a new key reuses the stored key for the same URL
only. A new provider test reopens the model assignment, and saving the model
assignment reopens the moderation test, because that test ran the previous chat model. Correct
a mistake before completing the wizard; afterwards the corpus model is fixed and a change
needs the explicit re-index.

The embedding provider is an operator choice; the stack bundles no model. A hosted
OpenAI-compatible embedding endpoint and a local Ollama service are both valid options.
The project's Hetzner VPS deployment uses OpenRouter's `baai/bge-m3` (see the OpenRouter
example below); local Ollama is not required.

Use the endpoint as seen from the backend container. If you choose local Ollama, expose
it to the Docker bridge and use `http://host.docker.internal:11434/v1` with model `bge-m3`
and 1024 dimensions. Keep the Ollama port closed at the firewall. `EMBEDDING_DIM` sets the
corpus dimension; the wizard shows that value and does not change it. The embedding model
and its dimension are fixed for a corpus; changing either is an explicit re-index, not a
settings change.

Embedding model ids are not checked by a list. The embedding dropdown offers only models that
the endpoint lists as embedding models, and it never offers chat models. OpenRouter lists them
at `/api/v1/embeddings/models`; its default model list contains text models only, so
`baai/bge-m3` is not in the chat list. Type the id exactly, then press **Test embedding**
before saving. The save stays disabled until the test passed for that exact id and the
multilingual setting. A vector of another length fails the test with
`dimension_mismatch`.

For OpenRouter with the wizard, use provider name `openrouter`, base URL
`https://openrouter.ai/api/v1`, use `embedding`, and model `baai/bge-m3`. You can check the
dimension yourself first:

```bash
printf "OpenRouter key: "; read -rs OPENROUTER_API_KEY; echo
curl -s https://openrouter.ai/api/v1/embeddings \
  -H "Authorization: Bearer $OPENROUTER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"baai/bge-m3","input":"Test"}' \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print(len(d["data"][0]["embedding"]) if "data" in d else d)'
```

The output must be `1024`.

## Check that the instance works

After setup:

1. Open `https://facts.example.org/` and sign in as the admin.
2. Submit a document at `/submit`.
3. Approve it in `/editorial`.
4. Wait until indexing finishes.
5. Run a check on `/`. Its evidence must cite the approved document.

The instance serves its own handbook at `https://facts.example.org/handbook/`, so help works
without internet access.

## Day-two operations

### Add or remove a model provider

Open **Admin → Providers and models** to change the provider list after setup. **Add
provider** registers another OpenAI-compatible endpoint: enter a name, its base URL, an
optional API key and whether it is local. Leave **Test connection before saving** checked
so the model list is queried with the entered key first; the status message reports how many
models answered. A provider name is unique, so adding an existing name is refused rather
than replacing the stored endpoint or key.

**Delete provider** asks for confirmation and removes the provider together with its
encrypted key. A provider that still has models, a role binding or setup-wizard state
referencing it is not deleted; the error names those references (for example `model
deepseek-flash` or `role fs-extract`). Historical usage keeps the provider name, so past
spend and call counts remain readable. Use **Replace API key** to rotate a key without
changing the endpoint; the new key is stored encrypted and never shown again.

Run a backup before every change and copy it off the server:

```bash
cd /opt/fact-spreader
make backup
```

The dump contains the authored state: documents, their original bytes where retained,
users, settings and usage. LightRAG is derived and can be rebuilt from approved documents.
Keep `backups/` out of Git and copy it to durable storage.

Retention redacts old contexts and rolls usage into monthly aggregates:

```bash
make retention
```

Both jobs are safe to schedule. A cron entry for the user in the `docker` group looks like
this:

```text
15 3 * * * cd /opt/fact-spreader && /usr/bin/make backup >> "$HOME/fact-spreader-backup.log" 2>&1
30 3 * * * cd /opt/fact-spreader && /usr/bin/make retention >> "$HOME/fact-spreader-retention.log" 2>&1
```

### Update a release

**Coming from 0.12.2 or older:** the updater ships starting with **0.13.0**, so a checkout
at `v0.12.2` or earlier does not have `make update-check` or `make update-latest` yet.
Do the first upgrade to 0.13.0 manually once, then use the updater for later releases:

```bash
cd /opt/fact-spreader
make backup   # copy the printed backup directory off the server before continuing
git fetch --tags origin
git checkout v0.13.0
# set APP_VERSION=0.13.0 in .env (replacing the previous APP_VERSION line)
docker compose pull
docker compose up -d --no-build
curl -k https://localhost:8443/healthz   # must report version 0.13.0
```

On that first upgrade, PostgreSQL moves to the release-tagged image
(`postgres-age-pgvector:16-0.13.0`) and Redis and LightRAG move to digest-pinned
references of the same versions (`7.4-alpine` and `v1.5.8`), so their containers are
recreated once. Also check that `docker-compose.override.yml` (if you use one) does not
substitute other images: the updater refuses overrides that change image names or tags.

Run the update from the normal deployed checkout as a maintenance job with a short
downtime. It requires the supported Linux x86-64 host, the local Docker daemon, the Docker
Compose plugin 2.24.4 or newer, and a clean checkout at a released tag. It is not a cron
command and it does not build local images.

```bash
cd /opt/fact-spreader
make update-check
make update-latest
```

`make update-check` only reads: it fetches the release tags, chooses the newest stable
`vMAJOR.MINOR.PATCH`, checks the target checkout and image availability, shows the release
notes, and makes no changes. `make update-latest` runs the same checks and then prints the
plan. Continue only after reading the shown changelog. It asks for the version number
again before it stops anything.

Before the maintenance window the update saves the old image references and pulls the
target images without building; no container is replaced yet. It then closes the edge,
lets the current worker job finish (the grace period defaults to six hours and can be set
with `UPDATE_WORKER_STOP_TIMEOUT`), stops the backend and LightRAG, and runs the existing
`make backup`. The database dump is checked and its directory is printed. **Copy that
backup off the server before relying on it.** The updater cannot verify an off-site copy.
It then switches the checkout and `APP_VERSION` together, starts a new backend first, and
starts the edge only after the backend reports the expected version and is ready. It ends
by checking both `/healthz` and `/readyz` through the public address. The target images
for PostgreSQL are tied to the app release; Redis and LightRAG are pinned by digest, so a
pull cannot silently change them as a side effect.

The updater refuses a dirty checkout, a current/reported version mismatch, an unsupported
host or Docker context, a missing image, a downgrade, or an override that substitutes
other images. It does not overwrite `/etc/fact-spreader/Caddyfile`; it warns when the
release changes the template, and you must merge any server-side change before an edge
that depends on it is restarted. Missing new environment variables are reported before
the maintenance window; the updater never invents values. Model changes and required
re-indexes remain explicit steps from the release notes.

The old release is restarted automatically only when a failure happens before a new
backend is started. Once a new backend has started, a migration may have run. The updater
then stops the new edge and workers and **does not restore the database automatically**,
because that would discard writes made after the backup. Decide explicitly whether to
restore the dump and return to the previous checked-out release, then rebuild the derived
LightRAG corpus if required. The previous files are saved under `.local/update-latest/`;
the backup directory is printed by the command.

**Coming from a release before 0.4.2**, the `lightrag` database also needs two privileges
once. Without them the LightRAG container exits with `permission denied for table ag_graph`
and restarts in a loop, because LightRAG 1.5.8 reads Apache AGE's own catalog:

```bash
docker compose exec -T postgres psql -U factspreader -d lightrag \
  -c "GRANT SELECT ON ag_catalog.ag_graph TO lightrag;" \
  -c "GRANT SELECT ON ag_catalog.ag_label TO lightrag;"
docker compose restart lightrag
```

The checkout, `APP_VERSION` and the image tag must name the same release. Do not leave the
checkout on `main` and pull an older image tag: the Compose file, migrations and Caddyfile
come from the checkout. `git fetch --tags` only downloads tags; check the tag out
explicitly. `APP_VERSION` has no `v` prefix, so `v0.13.0` becomes `APP_VERSION=0.13.0`.
`make stack-up` builds the checkout and tags local images; for a released version use the
published images with `docker compose pull` and `up --no-build`. `.env`,
`docker-compose.override.yml` and `/etc/fact-spreader/Caddyfile` are not tracked; they stay
in place across the checkout.

The named volumes are not part of the image. `postgres-data`, `redis-data` and
`lightrag-data` survive `pull`, `up`, `stop` and `down`, so documents, users, settings and
results remain in Postgres across an upgrade. The backend applies `alembic upgrade head`
on start; migrations are forward-only. `docker compose down -v` deletes the volumes.
Changing an embedding or extraction model still needs the explicit re-index, and the dump
from `make backup` is the rollback because there is no automatic downgrade.

The restart of `caddy` applies a changed Caddyfile. When the release changes the edge image
tag, Compose recreates the container anyway. If a release also changes
`deploy/caddy/Caddyfile`, compare it with your copy in `/etc/fact-spreader/Caddyfile` and
merge the change before you restart the edge.

### Inspect and stop

```bash
docker compose ps
docker compose logs -f --tail=200 backend worker caddy
docker compose stop
```

`docker compose down` keeps the named volumes. `docker compose down -v` deletes the
database, Redis and LightRAG volumes; there is no confirmation prompt.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| The edge is `unhealthy` | The localhost `/healthz` block is missing or the Caddyfile did not reload. Run `docker compose logs caddy`, then `docker compose restart caddy`. |
| No certificate for the hostname | The DNS record does not point at the server, port 80 or 443 is blocked, or another web server owns the port. Fix it, then `docker compose restart caddy`. Repeated failed requests can hit Let's Encrypt rate limits. |
| The browser warns about the certificate on an IP-only instance | A public IP is missing the `profile shortlived` ACME block. A private IP uses Caddy's internal CA; install `caddy-root.crt` on the client or use a DNS name. |
| Certificate lost after a container change | The `caddy-data` and `caddy-config` volumes are not mounted. The shipped `docker-compose.yml` mounts them; an older override must include them too. |
| `setup_token_not_configured` | `SETUP_TOKEN` is empty. Set it and run `docker compose up -d --force-recreate backend`. |
| The browser shows `502` | The backend is not healthy. Run `docker compose ps` and `docker compose logs backend`. |
| A page shows a module or 500 error after an upgrade, while a private window works | The open page or its service-worker cache still names a removed build chunk. Hard-reload; if needed, unregister the old service worker and clear site data in the browser's developer tools. The build-versioned service-worker cache clears the previous build on activation. |
| `docker compose` denies access | The user is not in the `docker` group, or the session predates the group change. Log out and back in. |
| Compose rejects `!override` | The Compose plugin is older than 2.24.4. Upgrade it. |
| Image pull is denied | The GHCR packages are private and `docker login ghcr.io` has not been done. |
| Provider or embedding checks fail in the wizard | The endpoint is unreachable from inside the backend container. Test the URL from the container, not just from the host. |
