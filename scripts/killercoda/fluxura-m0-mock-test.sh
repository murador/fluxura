#!/usr/bin/env bash
# Eseguire nel terminale Killercoda dopo il deploy del commit 8730a29.
set -euo pipefail
NS=fluxura
K=(kubectl -n "$NS")
"${K[@]}" rollout status deployment/postgres --timeout=180s
"${K[@]}" rollout status deployment/redis --timeout=180s
"${K[@]}" rollout status deployment/fluxura-worker --timeout=300s
# Attendere PostgreSQL anche dopo l'avvio del pod.
for i in $(seq 1 60); do
  if "${K[@]}" exec deployment/postgres -- pg_isready -U fluxura -d fluxura >/dev/null 2>&1; then break; fi
  sleep 2
done
"${K[@]}" exec deployment/postgres -- pg_isready -U fluxura -d fluxura
"${K[@]}" exec deployment/fluxura-worker -- alembic upgrade head
"${K[@]}" exec deployment/fluxura-worker -- celery -A fluxura.celery_app:celery_app inspect ping --timeout=10
# FastAPI TestClient usa httpx (normalmente già presente come dipendenza di Prefect).
"${K[@]}" exec deployment/fluxura-worker -- python -c 'import httpx' || {
  echo "httpx mancante: installarlo nel worker di laboratorio prima del test."
  exit 1
}
"${K[@]}" exec -i deployment/fluxura-worker -- env 'FLUXURA_REVIEWER_TOKENS={"mock-review-token":"reviewer-lab"}' python -u - <<'PY'
import copy
import hashlib
import secrets
from xml.etree import ElementTree as ET
from fastapi.testclient import TestClient
from fluxura.api.app import app
from fluxura.celery_app import celery_app
from fluxura.infrastructure.repository import InvoiceRepository

client = TestClient(app)
repo = InvoiceRepository()
auth = {"Authorization": "Bearer mock-review-token"}
base = 100000000 + secrets.randbelow(800000000)
while any(repo.get_state(base+i) is not None for i in range(3)):
    base = 100000000 + secrets.randbelow(800000000)
print("Invoice IDs:", base, base+1, base+2)

def check(label, condition):
    if not condition:
        raise AssertionError(label)
    print("PASS", label)

def response(method, route, expected, **kwargs):
    r = client.request(method, route, **kwargs)
    assert r.status_code == expected, (method, route, r.status_code, r.text)
    return r

def fixture(n):
    party = dict(denominazione="Azienda Test", piva="01234567890",
                 indirizzo="Via Roma 1", cap="00100", comune="Roma", provincia="RM")
    return dict(invoice_id=n, numero_fattura=f"{n}/2026", data="2026-01-15",
                cedente=party, destinatario={**party, "codice_destinatario":"ABC1234"},
                linee=[dict(descrizione="Servizio mock", quantita="2",
                            prezzo_unitario="100", aliquota_iva="22",
                            sconto_percentuale="5")])

def enqueue_and_wait(route, data, success=True, headers=None):
    r = response("POST", route, 202, json=data, headers=headers)
    result = celery_app.AsyncResult(r.json()["task_id"])
    value = result.get(timeout=120, propagate=False)
    print("Celery:", result.id, result.state, str(value)[:300])
    assert result.state == ("SUCCESS" if success else "FAILURE"), (result.state, value)
    return value

def output(n):
    r = response("GET", f"/invoices/{n}/output", 200, headers=auth)
    digest = hashlib.sha256(r.content).hexdigest()
    assert r.headers["x-output-sha256"] == digest
    assert r.headers["etag"] == f'"{digest}"'
    return digest, r.content

def review(n, digest, decision, code=200, **extra):
    return response("POST", f"/invoices/{n}/review", code, headers=auth,
                    json=dict(output_sha256=digest, decision=decision, **extra))

def state(n):
    return repo.get_state(n)["status"]

def pending(n, digest):
    r = response("GET", f"/invoices/{n}/review", 200, headers=auth).json()
    assert r["decision"] == "in_attesa" and r["output_sha256"] == digest
    assert state(n) == "xml_generato"

a, b, c = base, base+1, base+2
enqueue_and_wait("/invoices", fixture(a))
h, content = output(a)
pending(a,h)
root = ET.fromstring(content)
assert root.findtext(".//ImportoTotaleDocumento") == "231.80"
check("T01 XML valido, totale 231.80, in attesa", True)
response("GET", f"/invoices/{a}/output", 401)
response("GET", f"/invoices/{a}/output", 401, headers={"Authorization":"Bearer wrong-token"})
response("POST", f"/invoices/{a}/review", 401, json={"output_sha256":h,"decision":"approvata"})
check("T02 accessi non autenticati bloccati", True)
check("T03 SHA-256 ed ETag", True)
review(a,h,"approvata",422,reviewer_id="forged")
r = review(a,h,"approvata").json()
check("T04 approvazione autenticata", state(a)=="verificata" and r["reviewer_id"]=="reviewer-lab" and r["reviewed_at"])

original = fixture(b)
enqueue_and_wait("/invoices", original)
h1, xml1 = output(b)
pending(b,h1)
response("POST", f"/invoices/{b}/revisions", 409, json=original, headers=auth)
review(b,h1,"rifiutata",422)
pending(b,h1)
check("T05 motivazione obbligatoria", True)
reason = "Correggere prezzo unitario"
r = review(b,h1,"rifiutata",reason=reason).json()
check("T06 rifiuto persistito", state(b)=="xml_generato" and r["reason"]==reason and r["reviewer_id"]=="reviewer-lab")
assert output(b) == (h1,xml1)
review(b,h1,"approvata",409)

failure = enqueue_and_wait(f"/invoices/{b}/revisions", original, False, auth)
check("T07 XML identico resta rifiutato", state(b)=="xml_generato" and output(b)==(h1,xml1) and repo.get_output_review(b,h1)["decision"]=="rifiutata" and "già stato rifiutato" in str(failure))
corrected = copy.deepcopy(original)
corrected["linee"][0]["prezzo_unitario"]="90"
enqueue_and_wait(f"/invoices/{b}/revisions", corrected, True, auth)
h2, xml2 = output(b)
pending(b,h2)
check("T08 hash nuovo e nuova review", h2!=h1 and xml2!=xml1)
review(b,h1,"approvata",409)
pending(b,h2)
check("T09 hash obsoleto respinto", True)
review(b,h2,"approvata")
check("T10 nuova versione approvata", state(b)=="verificata")

invalid=fixture(c)
invalid["cedente"]["cap"]="ABCDE"
enqueue_and_wait("/invoices", invalid, False)
s=repo.get_state(c)
response("GET", f"/invoices/{c}/review", 409, headers=auth)
check("T11 XML non conforme", s["status"]=="errore_validazione" and bool(s["error"]))
old=repo.get_output_review(b,h1)
new=repo.get_output_review(b,h2)
check("T12 storico audit", old["decision"]=="rifiutata" and old["reason"]==reason and new["decision"]=="approvata" and old["reviewed_at"] and new["reviewed_at"])
print("TUTTI I TEST SUPERATI — 12/12")
print("ID da consultare:", a,b,c)
PY
