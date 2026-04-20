## Frappe Learning (LMS) – local + Kubernetes setup

Docker-based and Helm-based setup for [Frappe LMS](https://github.com/palash62/official-lms) with the `vgiskill_custom_app`.  
Use this README as the single source of truth to run the project locally or on a cluster.

---

### 1. Repository layout

- **`frappe-learning/`**: Local dev environment (`docker-compose.yml`, `init.sh`).
- **`frappe-custom-apps/`**: Your custom apps (e.g. `vgiskill_custom_app`). Must sit **next to** `frappe-learning/` so the relative volume `../frappe-custom-apps` works.
- **`helm/vgiskill/`**: Helm chart for deploying LMS + custom app to Kubernetes (GKE).
  - `values.yaml`: non-secret config (image, ingress, external DB flags, resources).
  - `values-secret.yaml`: **secrets overlay** (DB password, admin password) – not committed.
  - `scripts/generate-values-secret-from-env.py`: helper to generate `values-secret.yaml` from a `.env`.

---

### 2. Local development (Docker Compose)

From `frappe-learning/`:

```bash
docker compose up -d
```

- **Site:** `http://lms.localhost:8000`  
- **LMS app:** `http://lms.localhost:8000/lms`  
- **Login:** `Administrator / admin`

**Environment configuration** (local):

Set these under `frappe` → `environment` in `docker-compose.yml`, or in a `.env` file in `frappe-learning/`:

| Variable       | Default                                        | Description                                      |
|----------------|-----------------------------------------------|--------------------------------------------------|
| `LMS_REPO`     | `https://github.com/palash62/official-lms`   | LMS Git URL (your fork).                         |
| `LMS_BRANCH`   | `develop`                                     | Branch to clone/pull.                            |
| `CUSTOM_APPS`  | `vgiskill_custom_app`                         | Comma-separated custom app names in `../frappe-custom-apps`. |

**Useful commands**:

```bash
# Rebuild and restart (e.g. after changing LMS_BRANCH or CUSTOM_APPS)
docker compose up -d --force-recreate

# Shell into the bench container
docker compose exec frappe bash
```

---

### 3. Production / cluster deployment (Helm)

The Helm chart lives in `helm/vgiskill/`. It assumes:

- External MariaDB is already running and reachable.
- A PVC `vgiskill-frappe` exists and will hold the bench `sites/` data.

#### 3.1 Configure external database secrets

Create `frappe-learning/.env` and set at least:

```env
DB_HOST=10.30.0.2
DB_PORT=3306
DB_NAME=lms_db
DB_USER=vgi_skill
DB_PASSWORD=<real_db_password>

SITE_ADMIN_PASSWORD=<initial_Admin_password>
```

Then generate `values-secret.yaml`:

```bash
cd <repo-root>
python helm/vgiskill/scripts/generate-values-secret-from-env.py
```

This writes `helm/vgiskill/values-secret.yaml` like:

```yaml
frappe:
  siteAdminPassword: "<SITE_ADMIN_PASSWORD>"
  db:
    host: "10.30.0.2"
    port: 3306
    name: "lms_db"
    user: "vgi_skill"
    password: "<real_db_password>"
```

> **Do not commit** `values-secret.yaml`. It contains real credentials.

Alternatively, you can copy `values-secret.yaml.example` and edit it manually.

#### 3.2 Deploy / upgrade with Helm

From the repo root:

```bash
helm upgrade --install vgiskill ./helm/vgiskill \
  -f ./helm/vgiskill/values.yaml \
  -f ./helm/vgiskill/values-secret.yaml
```

Check status:

```bash
kubectl get pods
kubectl logs deploy/vgiskill-frappe --tail=100
```

If DB credentials are correct, the `vgiskill-frappe` pod should be `Running 1/1`.

---

### 4. Site configuration and encryption key

Frappe stores site-level settings (including DB settings and the `encryption_key`) in:

- `sites/lms.localhost/site_config.json` (inside the `vgiskill-frappe` PVC).

Example (current expected shape):

```json
{
  "db_host": "10.30.0.2",
  "db_name": "lms_db",
  "db_password": "vgiskill@2026",
  "db_port": 3306,
  "db_type": "mariadb",
  "db_user": "vgi_skill",
  "encryption_key": "JrZ1qA7T7KMOn0c1BVvEQ8VfR9LjjcB4GD9OBU0LKpI=",
  "host_name": "lab.vgiskill.ai"
}
```

**Important:**

- The `encryption_key` is used to encrypt sensitive values (like Email Account passwords).
- **Do not change this key** once the site is live.
- When migrating to a new cluster, always copy this same `site_config.json` (and the whole `sites/` folder) to preserve the key.

As long as the same PVC and `site_config.json` are reused, pod recreations will not break encryption or Forgot Password.

---

### 5. Email Account and Forgot Password

Forgot Password flows send emails using the configured outgoing Email Account:

- DocType: `Email Account`
- Example record: `VGI Skill Lab` (SMTP: `smtpout.secureserver.net`, etc.)

If you see an error like:

- `Failed to decrypt key Email Account.VGI Skill Lab.password – Encryption key is invalid!`

it means:

- The SMTP password was encrypted with a different `encryption_key` than the one currently in `site_config.json`.

**How to fix safely:**

1. Ensure `site_config.json` has the correct `encryption_key` (see section 4).  
2. Clear the stored encrypted password for the Email Account (either via DB or via “Reset Password”/`awaiting_password` flag).  
3. In Desk, open `Email Account > VGI Skill Lab`, re-enter the SMTP password, and Save.

After that, Forgot Password should work and will keep working across pod restarts as long as the same `encryption_key` is kept.

---

### 6. Troubleshooting cheatsheet

- **Frappe pod CrashLoopBackOff with MySQL `Access denied`**
  - Verify `DB_HOST`, `DB_USER`, `DB_PASSWORD` in `values-secret.yaml`.
  - Confirm MariaDB grants allow `vgi_skill@'%'` (or the cluster subnet) with that password.
  - Regenerate `values-secret.yaml` from `.env` and re-run Helm upgrade.

- **Email / Forgot Password failing with encryption error**
  - Check `sites/lms.localhost/site_config.json` has the expected `encryption_key`.
  - Clear the Email Account’s stored password (set `awaiting_password=1` and `password=NULL` for that account, or reset via UI), then re-enter it.

---

### 7. References

- Team LMS fork: [palash62/official-lms](https://github.com/palash62/official-lms)  
- Upstream LMS: [frappe/lms](https://github.com/frappe/lms)  
- Frappe Learning: [frappe.io/learning](https://frappe.io/learning)
