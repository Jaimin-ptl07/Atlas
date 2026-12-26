#!/bin/sh
# Create the tables, a project, and an operator. Runs once, in the Atlas image.
set -eu
alembic upgrade head
[ -e /setup/api-key ] && exit 0

admin() { python -m app.admin "$@"; }
tenant=$(admin create-tenant shop)
project=$(admin create-project "$tenant" support)
admin create-agent "$project" refund-bot >/dev/null
admin set-policy "$project" payments.refund /policies/refund.json
operator=$(admin create-user "$tenant" operator@shop.example)
admin set-role "$project" "${operator% *}" operator >/dev/null
printf 'Email:    operator@shop.example\nPassword: %s\n' "${operator#* }" >/setup/operator
admin create-key "$project" support-agent >/setup/api-key
