#!/usr/bin/env bash
# Writes the documents Byte queues in $DOCS_ROOT/inbox (Spec 9): one job at a time, oldest
# first, then exits. Runs as byte-docs from byte-docs.service, started by byte-docs.path and
# by byte-docs-boot.timer after each boot (the sweep below fails a job a reboot cut off, even
# with an empty inbox).
# Claude works in <id>/work/ with no file-reading tool; the markers sit one level above it.
# The journal gets ids, statuses and durations only, never the request or the document.
set -euo pipefail
DOCS_ROOT=${DOCS_ROOT:-/srv/byte-docs}
CLAUDE_BIN=${CLAUDE_BIN:-claude}
RENDER_PDF=${RENDER_PDF:-/opt/byte-docs/venv/bin/python /opt/byte-docs/render_pdf.py}
DOCS_TIMEOUT=${DOCS_TIMEOUT:-20m}
DOCS_MODEL=${DOCS_MODEL:-opus}
PROMPT_FILE=${PROMPT_FILE:-/opt/byte-docs/prompt.md}
INBOX=$DOCS_ROOT/inbox
ID='[0-9a-f]{12}'

# Title, request and attachment as Claude reads them; bytes pass through unchanged except "@":
# claude expands an @path mention in stdin into the file's content without any Read tool, so
# every "@" becomes "＠" (U+FF20; prompt.md says to write it back as "@").
read -r -d '' JOB_TEXT << 'PY' || true
import json, sys
job = json.load(open(sys.argv[1], encoding="utf-8"))
text = f"Título: {job['title']}\n\nPedido:\n{job['request']}\n"
if job.get("attachment"):
    text += "\nAnexo (dados reais do dono; use como fonte):\n" + job["attachment"] + "\n"
sys.stdout.buffer.write(text.replace("@", "\uff20").encode("utf-8"))
PY

fail() { printf '%s\n' "$2" > "$DOCS_ROOT/$1/failed"; status="failed: $2"; }

sweep_interrupted() {
  local dir id
  for dir in "$DOCS_ROOT"/*/; do
    id=$(basename "$dir")
    [[ $id =~ ^$ID$ && -e $dir/working && ! -e $dir/done && ! -e $dir/failed ]] || continue
    fail "$id" interrompido
    echo "$id $status"
  done
}

queued_oldest_first() {
  find "$INBOX" -maxdepth 1 -type f -regextype posix-extended -regex ".*/$ID\.json" \
    -printf '%T@ %f\n' 2> /dev/null | sort -n | cut -d' ' -f2 | sed 's/\.json$//'
}

# Returns 1 when the inbox file vanished (Byte deleted a queued job): nothing was taken.
run_job() {
  local id=$1 dir=$DOCS_ROOT/$1 start=$SECONDS rc=0 status="done"
  mkdir -p "$dir"
  if ! mv -T "$INBOX/$id.json" "$dir/job.json" 2> /dev/null; then
    rmdir "$dir" 2> /dev/null || true
    return 1
  fi
  : > "$dir/working"
  mkdir -p "$dir/work"
  python3 -I -c "$JOB_TEXT" "$dir/job.json" | (
    cd "$dir/work" && timeout -k 30s "$DOCS_TIMEOUT" "$CLAUDE_BIN" -p --model "$DOCS_MODEL" \
      --tools "Write,Edit,WebSearch,WebFetch" \
      --permission-mode dontAsk \
      --allowedTools "Write(./**)" "Edit(./**)" "WebSearch" "WebFetch" \
      --setting-sources user --strict-mcp-config --no-session-persistence \
      --append-system-prompt-file "$PROMPT_FILE"
  ) > "$dir/claude.log" 2>&1 || rc=$?
  if [[ $rc == 124 || $rc == 137 ]]; then
    fail "$id" "tempo esgotado"
  elif [[ ! -f $dir/work/index.html || -L $dir/work/index.html ]]; then
    fail "$id" "o Claude não gerou o documento"
  elif ! install -m 0660 "$dir/work/index.html" "$dir/index.html"; then
    fail "$id" "não consegui guardar o documento"
  else
    # The HTML is the document; a failed render only means no PDF.
    # shellcheck disable=SC2086  # RENDER_PDF is a command line: interpreter + script
    timeout -k 10s 3m $RENDER_PDF "$dir/index.html" "$dir/documento.pdf" > /dev/null 2>&1 \
      || rm -f "$dir/documento.pdf"
    : > "$dir/done"
  fi
  echo "$id $status (claude exit $rc, $((SECONDS - start))s)"
}

sweep_interrupted
took=1
while ((took)); do
  took=0
  for id in $(queued_oldest_first); do
    run_job "$id" && took=1
  done
done
# Whatever is left could not be taken (a temp file from a crashed write, junk, a job that will
# not move). byte-docs.path re-fires the moment this exits: pause so it cannot spin, then drop
# leftovers older than a minute. Queued jobs that would not move stay for /diagnostics.
if [ -n "$(find "$INBOX" -mindepth 1 -maxdepth 1 -print -quit 2> /dev/null)" ]; then
  sleep 65
  find "$INBOX" -mindepth 1 -maxdepth 1 -regextype posix-extended \
    ! \( -type f -regex ".*/$ID\.json" \) -mmin +1 -exec rm -rf -- {} + 2> /dev/null || true
fi
