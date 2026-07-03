"""
Web-based monitoring dashboard.

macOS ships an ancient Tk 8.5 with the system Python, whose ttk/aqua widgets
render as a blank window on modern macOS. Rather than depend on a working Tk,
this serves the dashboard as a local web page you open in your browser:

  - GET  /            -> the dashboard HTML (self-contained)
  - GET  /frame.jpg   -> latest captured frame as JPEG (live view)
  - GET  /status      -> JSON: status, runtime, attacks, totals, recent log
  - POST /start       -> start farm-only loop      (body: targets, goals)
  - POST /start_full  -> start full-auto           (body: modes, targets, goals)
  - POST /stop        -> stop
  - POST /preview     -> capture one frame now

Runs entirely on 127.0.0.1 (localhost) — nothing is exposed to the network.
"""

import json
import logging
import threading
import time
from collections import deque
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

logger = logging.getLogger(__name__)


class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = "Idle"
        self.run_start = None
        self.attacks = 0
        self.totals = {"gold": 0, "elixir": 0, "delixir": 0}
        self.log = deque(maxlen=200)


class WebGUI:
    def __init__(self, bot, msg_queue, host="127.0.0.1", port=8000):
        self.bot = bot
        self.msg_queue = msg_queue
        self.host = host
        self.port = port
        self.state = _State()
        self._server = None

    # ---- queue draining (bot -> state) ----
    def _drain_queue(self):
        while True:
            try:
                msg = self.msg_queue.get(timeout=0.5)
            except Exception:
                continue
            mtype = msg.get("type")
            with self.state.lock:
                if mtype == "log":
                    self.state.log.append(time.strftime("%H:%M:%S ") + msg.get("text", ""))
                elif mtype == "status":
                    st = msg.get("state", "unknown")
                    self.state.status = st
                    if st == "running":
                        self.state.run_start = time.time()
                    elif st in ("stopped", "error"):
                        self.state.run_start = None
                elif mtype == "alert":
                    self.state.log.append(time.strftime("%H:%M:%S ") + "ALERT: " + msg.get("text", ""))
                elif mtype == "totals":
                    d = msg.get("data", {})
                    self.state.attacks = d.get("attacks", 0)
                    self.state.totals = {k: d.get(k, 0) for k in ("gold", "elixir", "delixir")}

    # ---- lifecycle ----
    def serve_forever(self, open_browser=True):
        threading.Thread(target=self._drain_queue, daemon=True).start()

        handler = partial(_Handler, self)
        # find a free port starting at self.port
        for port in range(self.port, self.port + 20):
            try:
                self._server = ThreadingHTTPServer((self.host, port), handler)
                self.port = port
                break
            except OSError:
                continue
        if self._server is None:
            raise RuntimeError("Could not bind a local port for the web dashboard")

        url = f"http://{self.host}:{self.port}/"
        logger.info(f"Dashboard running at {url}")
        print(f"\n>>> COC Auto Farm dashboard:  {url}\n")
        if open_browser:
            try:
                import webbrowser
                webbrowser.open(url)
            except Exception:
                pass
        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self._server.shutdown()


class _Handler(BaseHTTPRequestHandler):
    def __init__(self, app, *args, **kwargs):
        self.app = app
        super().__init__(*args, **kwargs)

    # silence default stderr logging
    def log_message(self, *a):
        pass

    # ---- helpers ----
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return {}

    # ---- routing ----
    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            self._send(200, _PAGE, "text/html; charset=utf-8")
        elif self.path.startswith("/frame.jpg"):
            self._serve_frame()
        elif self.path.startswith("/status"):
            self._serve_status()
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        app = self.app
        bot = app.bot
        try:
            if self.path == "/start":
                d = self._read_json()
                bot.start(tuple(d.get("targets", (0, 0, 0))), tuple(d.get("goals", (0, 0, 0))))
                self._send(200, {"ok": True})
            elif self.path == "/start_full":
                d = self._read_json()
                modes = set(d.get("modes", []))
                if not modes:
                    self._send(400, {"error": "no modes selected"})
                    return
                bot.start_full_auto(modes, tuple(d.get("targets", (0, 0, 0))),
                                    tuple(d.get("goals", (0, 0, 0))))
                self._send(200, {"ok": True})
            elif self.path == "/stop":
                bot.stop()
                self._send(200, {"ok": True})
            elif self.path == "/preview":
                threading.Thread(target=bot.preview_once, daemon=True).start()
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(500, {"error": str(e)})

    def _serve_frame(self):
        frame = self.app.bot.get_last_frame()
        if frame is None:
            self._send(204, b"", "image/jpeg")
            return
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
        if not ok:
            self._send(204, b"", "image/jpeg")
            return
        self._send(200, buf.tobytes(), "image/jpeg")

    def _serve_status(self):
        s = self.app.state
        with s.lock:
            runtime = int(time.time() - s.run_start) if s.run_start else 0
            self._send(200, {
                "status": s.status,
                "runtime": runtime,
                "attacks": s.attacks,
                "totals": s.totals,
                "log": list(s.log)[-60:],
            })


_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>COC Auto Farm — Monitor</title>
<style>
 *{box-sizing:border-box} body{margin:0;font:14px -apple-system,Helvetica,Arial;background:#0f1115;color:#e6e6e6}
 header{padding:10px 16px;background:#171a21;border-bottom:1px solid #262b36;font-weight:600}
 .wrap{display:flex;gap:14px;padding:14px;height:calc(100vh - 46px)}
 .panel{background:#171a21;border:1px solid #262b36;border-radius:10px;padding:12px}
 .left{width:300px;flex:0 0 300px;overflow:auto}
 .right{flex:1;display:flex;flex-direction:column;gap:12px;min-width:0}
 h3{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#8b93a7}
 label{display:flex;justify-content:space-between;align-items:center;margin:4px 0;color:#cdd3df}
 input[type=number]{width:110px;background:#0f1115;border:1px solid #303644;color:#e6e6e6;border-radius:6px;padding:4px 6px}
 .modes label{justify-content:flex-start;gap:8px}
 button{width:100%;margin:5px 0;padding:9px;border:0;border-radius:8px;font-weight:600;cursor:pointer;color:#fff}
 .b-farm{background:#2d6cdf}.b-full{background:#1f9d57}.b-stop{background:#c0392b}.b-prev{background:#444b5a}
 button:disabled{opacity:.45;cursor:not-allowed}
 .view{flex:1;background:#000;border-radius:10px;display:flex;align-items:center;justify-content:center;overflow:hidden;border:1px solid #262b36}
 .view img{max-width:100%;max-height:100%}
 .stats{display:flex;gap:18px}
 .stat .k{color:#8b93a7;font-size:11px}.stat .v{font-size:16px;font-weight:700}
 #log{height:150px;overflow:auto;background:#0b0d11;border:1px solid #262b36;border-radius:8px;padding:8px;font:12px ui-monospace,Menlo,monospace;white-space:pre-wrap}
 .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px;background:#888;vertical-align:middle}
</style></head><body>
<header>⚔️ COC Auto Farm — Monitor <span style="float:right;font-weight:400;color:#8b93a7;font-size:12px">Hotkeys: F7 Start · F6 Stop</span></header>
<div class="wrap">
 <div class="panel left">
   <h3>Attack thresholds</h3>
   <label>Min Gold <input id=mg type=number value=200000></label>
   <label>Min Elixir <input id=me type=number value=200000></label>
   <label>Min Dark <input id=md type=number value=0></label>
   <h3 style="margin-top:14px">Goals (stop at)</h3>
   <label>Total Gold <input id=gg type=number value=5000000></label>
   <label>Total Elixir <input id=ge type=number value=5000000></label>
   <label>Total Dark <input id=gd type=number value=0></label>
   <h3 style="margin-top:14px">Auto modes (tick what runs)</h3>
   <div class="modes">
     <label><input type=checkbox id=cf checked> Attack (farm)</label>
     <label><input type=checkbox id=cc checked> Collect</label>
     <label><input type=checkbox id=cu checked> Upgrade Town Hall</label>
     <label><input type=checkbox id=cg checked> Gems</label>
   </div>
   <div style="margin-top:14px">
     <button class=b-farm onclick="start()">Start Farm</button>
     <button class=b-full onclick="startFull()">Start Full Auto</button>
     <button class=b-stop id=stopb onclick="post('/stop')" disabled>Stop</button>
     <button class=b-prev onclick="post('/preview')">Preview frame</button>
   </div>
   <div style="margin-top:14px;padding:10px;background:#0b0d11;border:1px solid #262b36;border-radius:8px">
     <h3 style="margin:0 0 6px">Hotkeys</h3>
     <div style="color:#cdd3df"><b style="color:#1f9d57">F7</b> — Start</div>
     <div style="color:#cdd3df"><b style="color:#c0392b">F6</b> — Stop</div>
     <div style="color:#8b93a7;font-size:11px;margin-top:4px">Work even when BlueStacks is focused</div>
   </div>
 </div>
 <div class="right">
   <div class="view"><img id=view alt="live view — click Preview frame"></div>
   <div class="panel stats">
     <div class=stat><div class=k>Status</div><div class=v><span class=dot id=dot></span><span id=st>—</span></div></div>
     <div class=stat><div class=k>Runtime</div><div class=v id=rt>00:00</div></div>
     <div class=stat><div class=k>Attacks</div><div class=v id=at>0</div></div>
     <div class=stat><div class=k>Loot</div><div class=v id=lt>Gold 0 · Elixir 0 · Dark 0</div></div>
   </div>
   <div class="panel" style="flex:0"><h3>Activity log</h3><div id=log></div></div>
 </div>
</div>
<script>
 const $=id=>document.getElementById(id);
 const tg=()=>({targets:[+$('mg').value,+$('me').value,+$('md').value],goals:[+$('gg').value,+$('ge').value,+$('gd').value]});
 async function post(url,body){await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});}
 function start(){post('/start',tg());}
 function startFull(){const m=[];if($('cf').checked)m.push('farm');if($('cc').checked)m.push('collect');if($('cu').checked)m.push('upgrade');if($('cg').checked)m.push('gems');if(!m.length){alert('Pick at least one mode');return;}post('/start_full',{...tg(),modes:m});}
 function fmt(n){return (n||0).toLocaleString();}
 async function refreshFrame(){
   try{
     const r=await fetch('/frame.jpg?t='+Date.now());
     if(r.status===200){
       const b=await r.blob();const u=URL.createObjectURL(b);const img=$('view');
       if(img._u)URL.revokeObjectURL(img._u);img._u=u;img.src=u;img.alt='';
     }
   }catch(e){}
 }
 async function poll(){
   try{const r=await fetch('/status');const s=await r.json();
     $('st').textContent=s.status;
     const run=['running','farming'].includes(s.status);
     $('dot').style.background=run?'#1f9d57':(s.status=='error'?'#c0392b':'#888');
     $('stopb').disabled=!run;
     const m=Math.floor(s.runtime/60),sec=s.runtime%60;$('rt').textContent=String(m).padStart(2,'0')+':'+String(sec).padStart(2,'0');
     $('at').textContent=s.attacks;
     const t=s.totals||{};$('lt').textContent='Gold '+fmt(t.gold)+' · Elixir '+fmt(t.elixir)+' · Dark '+fmt(t.delixir);
     const lg=$('log');lg.textContent=(s.log||[]).join('\\n');lg.scrollTop=lg.scrollHeight;
   }catch(e){}
 }
 setInterval(refreshFrame,500);setInterval(poll,1000);poll();refreshFrame();
</script>
</body></html>"""
