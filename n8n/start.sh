#!/bin/sh
# Prepares n8n and then starts it: the login, the secret and the reminder workflow.
# The import runs only after a change, because it needs about a minute.
set -eu

folder=/home/node/.n8n
setup=/setup
n8n_code=/usr/local/lib/node_modules/n8n

if [ -z "${REMINDER_SECRET:-}" ] || [ -z "${OWNER_PASSWORD:-}" ]; then
  echo "REMINDER_SECRET and N8N_OWNER_PASSWORD must be set in .env"
  exit 1
fi

# n8n wants the password as a bcrypt hash. It sets the login again at every start.
N8N_INSTANCE_OWNER_PASSWORD_HASH=$(
  cd "$n8n_code"/node_modules/.pnpm/bcryptjs@*/node_modules/bcryptjs
  node -e 'console.log(require("./index.js").hashSync(process.env.OWNER_PASSWORD, 10))'
)
export N8N_INSTANCE_OWNER_PASSWORD_HASH
# n8n asks for this password in the mode without a helper process. Nobody uses it.
N8N_RUNNERS_AUTH_TOKEN=$(head -c 32 /dev/urandom | sha256sum | cut -c1-64)
export N8N_RUNNERS_AUTH_TOKEN

if [ ! -f "$folder/first-start-done" ]; then
  # A new database gets its encryption key only from a normal start, and an import needs that key.
  # On another port, so that Docker does not call it ready.
  echo "First start: preparing the n8n database ..."
  N8N_PORT=5670 n8n start &
  first=$!
  until wget -q --spider http://127.0.0.1:5670/healthz/readiness 2>/dev/null; do
    kill -0 "$first" || exit 1
    sleep 2
  done
  sleep 5
  kill "$first"
  wait "$first" || true
  touch "$folder/first-start-done"
fi

wanted=$({ cat "$setup/reminders.json"; echo "$REMINDER_SECRET"; } | sha256sum)
if [ "$(cat "$folder/setup-done" 2>/dev/null)" != "$wanted" ]; then
  echo "Importing the reminder workflow ..."
  file=$(mktemp)
  trap 'rm -f "$file"' EXIT
  node -e '
    const data = { name: "X-Reminder-Secret", value: process.env.REMINDER_SECRET }
    const id = "clinicSecret0001", name = "Clinic backend", type = "httpHeaderAuth"
    console.log(JSON.stringify([{ id, name, type, data }]))
  ' > "$file"
  # These commands can fail without an error code, so their words are checked.
  n8n import:credentials --input="$file" | tee /tmp/import.log
  grep -q "Successfully imported 1 credential" /tmp/import.log
  rm -f "$file"
  n8n import:workflow --input="$setup/reminders.json" | tee /tmp/import.log
  grep -q "Successfully imported 1 workflow" /tmp/import.log
  n8n publish:workflow --id=clinicReminders1
  echo "$wanted" > "$folder/setup-done"
fi

# Not needed any more, so no workflow could read them.
unset REMINDER_SECRET OWNER_PASSWORD
exec n8n start
