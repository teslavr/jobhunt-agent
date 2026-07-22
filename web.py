#!/usr/bin/env python3
"""Local click-through UI for the job agent. No internet exposure, no new deps.

    python3 web.py        # opens http://127.0.0.1:8765

Wraps the same CLIs (run.py / apply.py / linkedin_searches.py) so behaviour matches.
It NEVER submits anything — buttons only fetch, prepare packages, and open files.
"""
import datetime as _dt
import glob
import html
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
PORT = 8765
STATE = {"running": False, "log": "", "date": None}
LOCK = threading.Lock()


# --------------------------------------------------------------------- helpers
def latest_date():
    files = sorted(glob.glob(os.path.join(ROOT, "digests", "jobs_*.json")))
    if not files:
        return None
    m = re.search(r"jobs_(\d{4}-\d{2}-\d{2})\.json", files[-1])
    return m.group(1) if m else None


def load_jobs(date):
    if not date:
        return []
    path = os.path.join(ROOT, "digests", f"jobs_{date}.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_pipeline_bg():
    with LOCK:
        if STATE["running"]:
            return
        STATE["running"] = True
        STATE["log"] = "Fetching companies + feeds… (2–3 min)"

    def worker():
        date = _dt.datetime.utcnow().strftime("%Y-%m-%d")
        try:
            p = subprocess.run([PY, "run.py", "--date", date], cwd=ROOT,
                               capture_output=True, text=True, timeout=900)
            out = (p.stdout + p.stderr).strip().splitlines()
            STATE["log"] = out[-3] if out else "done"
            STATE["date"] = date
        except Exception as e:  # noqa: BLE001
            STATE["log"] = f"error: {e}"
        finally:
            STATE["running"] = False

    threading.Thread(target=worker, daemon=True).start()


def prepare_application(date, idx):
    p = subprocess.run([PY, "apply.py", "--date", date, "--id", str(idx)], cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    m = re.search(r"(/.*/applications/[^\s]+/)", out)
    if not m:
        return {"error": out.strip()[-400:] or "apply failed"}
    folder = m.group(1).rstrip("/")
    files = [f for f in ("resume.pdf", "resume.docx", "cover_letter.pdf",
                         "cover_letter.docx", "checklist.md")
             if os.path.exists(os.path.join(folder, f))]
    apply_url = ""
    am = re.search(r"apply yourself at:\s*\n\s*(\S+)", out)
    if am:
        apply_url = am.group(1)
    return {"folder": folder, "files": files, "apply_url": apply_url}


def safe_path(path):
    """Only allow serving files inside applications/ or digests/."""
    real = os.path.realpath(path)
    for sub in ("applications", "digests", "linkedin_searches.md"):
        base = os.path.realpath(os.path.join(ROOT, sub))
        if real == base or real.startswith(base + os.sep):
            return real
    return None


# ------------------------------------------------------------------- rendering
_PASS = {"strong": ("#0a7d34", "✅ strong"), "likely": ("#0a7d34", "🟢 likely"),
         "stretch": ("#9a6a00", "🟡 stretch"), "blocked": ("#b00020", "⛔ blocked")}


def esc(s):
    return html.escape(str(s or ""))


def track_labels():
    """Track display names come from config.yaml, so this UI has nothing hard-coded."""
    try:
        import yaml
        with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception:  # noqa: BLE001 — the UI still works without labels
        return {}
    return {k: (v.get("label", k) if isinstance(v, dict) else k)
            for k, v in (cfg.get("tracks") or {}).items()}


def job_card(j, labels=None):
    cf = j.get("candidate_fit") or {}
    rf = j.get("role_fit") or {}
    pc, pl = _PASS.get(cf.get("verdict", ""), ("#555", cf.get("verdict", "?")))
    track = (labels or {}).get(j.get("track"), j.get("track", ""))
    pol = "📍 " if j.get("region") == "local" else ""
    sal = f" · 💰 {esc(j.get('salary_summary'))}" if j.get("salary_summary") else ""
    strengths = "".join(f"<li>{esc(s)}</li>" for s in cf.get("strengths", [])[:3])
    gaps = "".join(f"<li class='warn'>⚠️ {esc(g)}</li>" for g in cf.get("gaps", []))
    pluses = "".join(f"<li>👍 {esc(x)}</li>" for x in rf.get("pluses", []))
    flags = "".join(f"<li class='warn'>⚠️ {esc(x)}</li>" for x in rf.get("flags", []))
    reasons = "".join(f"<li>{esc(r)}</li>" for r in j.get("reasons", []))
    return f"""
    <div class="card">
      <div class="chead">
        <span class="score">{esc(j.get('score'))}</span>
        <div>
          <div class="title">{pol}{esc(j.get('title'))}</div>
          <div class="sub">{esc(j.get('company'))} · {track} · 📍 {esc(j.get('location') or 'Remote')}{sal}</div>
        </div>
      </div>
      <div class="fit">
        <span class="pass" style="color:{pc}">{pl}</span>
        <span class="suits">Suits you: <b>{esc(rf.get('score','?'))}/100</b></span>
      </div>
      <details><summary>Why + fit details</summary>
        <div class="cols">
          <div><b>Do you pass?</b><ul>{strengths}{gaps or ''}</ul></div>
          <div><b>Suits you?</b><ul>{pluses}{flags or ''}</ul></div>
          <div><b>Why scored</b><ul>{reasons}</ul></div>
        </div>
      </details>
      <div class="actions">
        <a class="btn ghost" href="{esc(j.get('url'))}" target="_blank">Open posting ↗</a>
        <button class="btn" onclick="prep({esc(j.get('idx'))}, this)">📝 Prepare application</button>
        <span class="result" id="r{esc(j.get('idx'))}"></span>
      </div>
    </div>"""


def page():
    date = STATE["date"] or latest_date()
    jobs = load_jobs(date)
    labels = track_labels()
    cards = "".join(job_card(j, labels) for j in jobs) \
        or "<p class='muted'>No digest yet — click <b>Refresh</b>.</p>"
    stamp = f"Digest: <b>{date}</b> · {len(jobs)} roles" if date else "No digest yet"
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job agent</title><style>
:root{{color-scheme:light dark}}
body{{font:15px/1.5 -apple-system,system-ui,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1a1a1a}}
@media(prefers-color-scheme:dark){{body{{background:#14161a;color:#e8e8e8}}.card{{background:#1e2127;border-color:#2c313a}}.btn.ghost{{color:#8ab4f8}}}}
header{{position:sticky;top:0;background:inherit;padding:14px 20px;border-bottom:1px solid #ddd;display:flex;gap:14px;align-items:center;flex-wrap:wrap}}
h1{{font-size:18px;margin:0}}.muted{{color:#888}}
.wrap{{max-width:900px;margin:0 auto;padding:18px}}
.card{{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 2px rgba(0,0,0,.04)}}
.chead{{display:flex;gap:12px;align-items:flex-start}}
.score{{background:#eef2ff;color:#3730a3;font-weight:700;border-radius:8px;padding:4px 9px;min-width:34px;text-align:center}}
.title{{font-weight:650}}.sub{{color:#666;font-size:13px}}
.fit{{margin:8px 0;font-size:14px}}.fit .pass{{font-weight:650;margin-right:14px}}
.cols{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-top:8px}}
.cols ul{{margin:4px 0;padding-left:18px}}.cols li{{font-size:13px}}.warn{{color:#9a6a00}}
.actions{{margin-top:10px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
.btn{{background:#2563eb;color:#fff;border:0;border-radius:8px;padding:8px 12px;font-size:14px;cursor:pointer;text-decoration:none}}
.btn.ghost{{background:transparent;color:#2563eb;border:1px solid #cdd6e4}}
.btn.apply{{background:#0a7d34}}
.result{{font-size:13px}}.result a{{margin-right:10px}}
summary{{cursor:pointer;color:#2563eb;font-size:13px}}
#status{{font-size:13px;color:#666}}
</style></head><body>
<header>
  <h1>🎯 Job agent</h1>
  <span class="muted" id="stamp">{stamp}</span>
  <button class="btn" onclick="refresh(this)" id="refreshBtn">🔄 Refresh (2–3 min)</button>
  <a class="btn ghost" href="/linkedin">🔎 LinkedIn feed searches</a>
  <span id="status"></span>
</header>
<div class="wrap">{cards}</div>
<script>
async function refresh(btn){{
  btn.disabled=true; document.getElementById('status').textContent='Fetching… this takes 2–3 min.';
  await fetch('/refresh',{{method:'POST'}}); poll();
}}
async function poll(){{
  const s=await (await fetch('/status')).json();
  if(s.running){{document.getElementById('status').textContent='⏳ '+s.log; setTimeout(poll,3000);}}
  else{{document.getElementById('status').textContent='✅ '+s.log+' — reloading…'; setTimeout(()=>location.reload(),900);}}
}}
async function prep(idx,btn){{
  btn.disabled=true; const box=document.getElementById('r'+idx); box.textContent='Preparing…';
  const r=await (await fetch('/apply?idx='+idx,{{method:'POST'}})).json();
  btn.disabled=false;
  if(r.error){{box.textContent='⚠️ '+r.error; return;}}
  let h='';
  for(const f of r.files){{h+='<a href="/file?path='+encodeURIComponent(r.folder+'/'+f)+'" target="_blank">'+f+'</a>';}}
  if(r.apply_url) h+='<a class="btn apply" href="'+r.apply_url+'" target="_blank">Apply on site ↗</a>';
  box.innerHTML=h;
}}
</script></body></html>"""


def linkedin_page():
    subprocess.run([PY, "linkedin_searches.py"], cwd=ROOT, capture_output=True, text=True)
    path = os.path.join(ROOT, "linkedin_searches.md")
    md = open(path, encoding="utf-8").read() if os.path.exists(path) else "run linkedin_searches.py"
    # crude md -> html
    out = []
    for line in md.splitlines():
        if line.startswith("## "):
            out.append(f"<h2>{esc(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{esc(line[2:])}</h1>")
        elif line.strip().startswith("- "):
            m = re.search(r"(https?://\S+)", line)
            label = re.sub(r"https?://\S+", "", line[2:]).strip(" :·—")
            if m:
                out.append(f'<p>· {esc(label)} <a href="{esc(m.group(1))}" target="_blank">open ↗</a></p>')
            else:
                out.append(f"<p>{esc(line[2:])}</p>")
        elif line.strip():
            out.append(f"<p class='muted'>{esc(line)}</p>")
    body = "\n".join(out)
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>LinkedIn searches</title>
<style>body{{font:15px/1.6 system-ui,sans-serif;max-width:820px;margin:0 auto;padding:20px;color:#1a1a1a}}
@media(prefers-color-scheme:dark){{body{{background:#14161a;color:#e8e8e8}}}}
a{{color:#2563eb}}.muted{{color:#888;font-size:13px}}h2{{margin-top:24px}}</style></head>
<body><a href="/">← back</a>{body}</body></html>"""


# ------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def _send(self, body, ctype="text/html; charset=utf-8", code=200):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/":
            self._send(page())
        elif u.path == "/status":
            self._send(json.dumps(STATE), "application/json")
        elif u.path == "/linkedin":
            self._send(linkedin_page())
        elif u.path == "/file":
            q = urllib.parse.parse_qs(u.query)
            real = safe_path(q.get("path", [""])[0])
            if not real or not os.path.isfile(real):
                self._send("not found", code=404)
                return
            ext = os.path.splitext(real)[1].lower()
            ctype = {".pdf": "application/pdf", ".md": "text/plain; charset=utf-8",
                     ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}.get(ext, "application/octet-stream")
            with open(real, "rb") as f:
                self._send(f.read(), ctype)
        else:
            self._send("not found", code=404)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/refresh":
            run_pipeline_bg()
            self._send(json.dumps({"ok": True}), "application/json")
        elif u.path == "/apply":
            q = urllib.parse.parse_qs(u.query)
            idx = q.get("idx", ["0"])[0]
            date = STATE["date"] or latest_date()
            self._send(json.dumps(prepare_application(date, idx)), "application/json")
        else:
            self._send("not found", code=404)

    def log_message(self, *a):  # quiet
        pass


def main():
    STATE["date"] = latest_date()
    url = f"http://127.0.0.1:{PORT}"
    print(f"Job agent UI → {url}   (Ctrl-C to stop)")
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
