# StatsCrazy beta on Northflank

Build the `production` branch from the repository root with `Dockerfile`. The image serves React, its static assets, and the read-only Django GraphQL API on port `8000`. Keep the web service, jobs, and Neo4j in the same Northflank project and connect Django to Supabase for PostgreSQL.

## Developer Sandbox sizing

The beta passed a local smoke test with a 256 MiB web container and a 1 GiB Neo4j container. For Neo4j, set `NEO4J_server_memory_heap_initial__size=192m`, `NEO4J_server_memory_heap_max__size=320m`, and `NEO4J_server_memory_pagecache_size=192m`. Use a 6 GiB NVMe volume for the graph. Northflank enforces that minimum for this storage class in the beta project. Check the web, graph, storage, and jobs against the Sandbox allowance. Allow for a cold Neo4j start before sending traffic.

[Northflank Sandbox pricing](https://northflank.com/pricing/)

## Services and secrets

| Resource | Configuration |
| --- | --- |
| Web | Build the root Dockerfile from `production`. Expose port `8000` as HTTP via Northflank. For an invite-only beta, apply a Northflank access policy to that port. |
| PostgreSQL | Connect to the dedicated `statscrazy` database through the Supabase session pooler. Django uses the `statscrazy_django` login and its own `statscrazy` schema. |
| Neo4j | Start with `neo4j:2026.09.0` to match the source store. Give one instance a persistent volume mounted at `/data` and expose Bolt port `7687` privately. Set `NEO4J_AUTH` to the new service credentials. |
| Health checks | Use a CMD probe inside the container for each endpoint so the request uses the allowed hostname `localhost`. Run `python -c 'from urllib.request import urlopen; urlopen("http://localhost:8000/healthz", timeout=5).close()'` for liveness and replace `/healthz` with `/readyz` for readiness. |

Set these runtime variables through Northflank secrets.

| Variable | Value |
| --- | --- |
| `DJANGO_ENV` | `production` |
| `DJANGO_SECRET_KEY` | A fresh random value of at least 50 characters |
| `DJANGO_ALLOWED_HOSTS` | `localhost` plus the exact web hostname, comma-separated, with no schemes or ports |
| `POSTGRES_HOST`, `POSTGRES_PORT` | Supabase session pooler hostname and `5432` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `statscrazy`, `statscrazy_django.<project-ref>`, and the dedicated login's password |
| `POSTGRES_SSLMODE`, `PGSSLROOTCERT` | `verify-full` and the mounted path to Supabase's `prod-ca-2021.crt` |
| `NEO4J_URL`, `NEO4J_PORT` | Private Neo4j DNS hostname and `7687` |
| `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | Neo4j service credentials and `neo4j` |
| `STAT_PUBLISH_TIME_ZONE` | `America/Phoenix` |

Northflank terminates TLS and redirects public HTTP to HTTPS. Keep `DJANGO_TRUST_PROXY_HTTPS` unset until the ingress is verified to replace or strip client-supplied `X-Forwarded-Proto`. With the default edge setup, Django's deploy check reports two HTTPS warnings because it cannot see that edge configuration.

[Northflank networking](https://northflank.com/docs/v1/application/network/networking-on-northflank) · [Supabase connection settings](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Persistent volumes](https://northflank.com/docs/v1/application/databases-and-persistence/add-a-volume)

## First release

1. Run `python manage.py migrate --noinput` in a manual job using the web build and its runtime secrets. Run that job before routing beta traffic and for releases that change migrations.
2. Restore the graph into the fresh Neo4j volume before starting Neo4j. Use a native dump of the source `neo4j` database, leaving the production `system` database and its credentials separate. Use the matching image version and verify the graph before serving traffic.
3. Export and restore the saved feed posts. From the local Django container run `python manage.py dumpdata League.PublishedStat --output /tmp/published-stats.json` and copy the file out. Upload it to a container using the production image and secrets, then run `python manage.py loaddata /tmp/published-stats.json` against the freshly migrated production database. Keep the export in private storage.
4. Create a cron job using the same build and runtime secrets. Run `python manage.py publish_daily_stat` at `5 0 * * *` in `America/Phoenix` with concurrent runs forbidden. Configure retries for transient failures. The database enforces one post per calendar day and retains earlier posts.
5. Verify the HTTPS homepage, `/readyz`, a populated game search and box score, player season stats, and the published feed. Check the first successful cron run and confirm the number of posts did not increase on a same-day retry.

For a native Community Edition snapshot, schedule a short maintenance window for the local database. Stop Neo4j cleanly before dumping its volume and bring it back up as soon as the dump completes. Use `neo4j-admin database dump --to-path=/backups neo4j` in a container with the source data and backup directories mounted. Restore with `neo4j-admin database load --from-path=/backups neo4j` on a fresh, offline target volume. Confirm the expected games, plays, events, and player links before promotion. Keep database dumps out of Git and out of the image build context.

Historical imports and AI enrichment use different workers from the HTTP service and daily stat job. Keep the existing development queue there until production needs new imports. Keep its sports provider credentials and Ollama configuration scoped to those workers.

[Neo4j offline backups](https://neo4j.com/docs/operations-manual/current/backup-restore/offline-backup/) · [Northflank file transfers](https://northflank.com/docs/v1/api/copy-files) · [Northflank scheduled jobs](https://northflank.com/docs/v1/application/run/run-an-image-once-or-on-a-schedule)
