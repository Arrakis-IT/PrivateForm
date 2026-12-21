# PrivateForm

Privacy-first medical form platform for healthcare professionals.

## 🔒 Privacy & Security

- Zero data persistence (patient data deleted immediately after email delivery)
- End-to-end encryption (AES-256)
- No cookies, no tracking
- GDPR compliant
- **Open source**

## 📜 License

This project is licensed under the **GNU Affero General Public License v3.0** (AGPL-3.0).

This means:
- ✅ You can view, audit, and study the code
- ✅ You can use it for your own medical practice
- ✅ You can modify and improve it
- ⚠️ If you deploy a modified version as a web service, you MUST publish your source code
- ⚠️ You cannot create a proprietary/closed-source competitor

See LICENSE for full terms.

## 🧪 Tests

The test suite only needs Docker:

```bash
bash scripts/run-tests.sh
```

It starts a throwaway PostgreSQL (in memory, no published ports) and runs
pytest in a container with the same Python and system packages as production.
Both are removed afterwards, and the script exits with pytest's exit code.
Extra arguments go to pytest, e.g. `bash scripts/run-tests.sh -k reset -x`.

- Covers sessions (password reset and change, account deletion, logout,
  crafted JWTs), email links (hashed, lifetime, single use), the logout
  denylist, the pages around them, SQL error logging and the migrations from
  schema 0002.
- Uses no real secrets: keys are generated at random on every run, emails are
  captured in memory and nothing is sent.
- Test files (`tests/`, `Dockerfile.test`, `docker-compose.test.yml`,
  `requirements-dev.*`) are not part of the production image.
- Test dependencies are in `requirements-dev.in`, locked in
  `requirements-dev.txt` (regenerate on Linux with Python 3.12, like
  `requirements.txt`).

## 🔐 Security Audits

We welcome security researchers to audit this code. Please report vulnerabilities responsibly to privateform@arrakis.lu

## 🏥 For Medical Professionals

Interested in using PrivateForm in a different way? Contact us at privateform@arrakis.lu