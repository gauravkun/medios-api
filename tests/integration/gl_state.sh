#!/bin/bash
# Quick state check of guideline overview / syndrome / diffs for frontend testing
B=${EXPO_PUBLIC_BACKEND_URL:-http://localhost:8001}
T=${1:-medios-test-reviewer1-token}
H="Authorization: Bearer $T"
echo "== overview ($T)"
curl -s -H "$H" "$B/api/clinical/guidelines" | python3 -c "
import json,sys; d=json.load(sys.stdin); print({k:v for k,v in d.items() if k!='syndromes'})
for s in d.get('syndromes',[]): print(json.dumps(s)[:300])"
echo "== org"
curl -s -H "$H" "$B/api/clinical/orgs/me" | head -c 400; echo
for k in enteric_fever malaria; do
echo "== $k"
curl -s -H "$H" "$B/api/clinical/guidelines/$k" | python3 -c "
import json,sys; d=json.load(sys.stdin)
c=d.get('chief') or {}; h=d.get('hospital') or {}
print('scope',d.get('effective_scope'),'chief',c.get('id'),c.get('status'),c.get('version'),c.get('created_by'),'hosp',h.get('version'),'outdated',d.get('hospital_outdated'))
for x in d.get('differences',[]): print(' diff',x['id'],x['status'],len(x['items']),[i['decision'] for i in x['items']])"
done
