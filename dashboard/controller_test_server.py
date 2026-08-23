"""Fast, read-only controller state endpoint and browser tester UI."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from controller_input import ControllerReader

READER = ControllerReader()

PAGE = r"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>
*{box-sizing:border-box}body{margin:0;padding:18px 24px 22px;background:#0e1117;color:#e8edf7;font:14px system-ui,sans-serif}.top{max-width:780px;margin:auto;display:flex;justify-content:space-between;align-items:center}.pill{padding:5px 10px;border-radius:99px;background:#202634;color:#aeb8cb}.pill.ok{background:#0d3a2a;color:#6cf0a9}.controller{max-width:780px;margin:16px auto 0;padding:18px 28px 24px;border:1px solid #30394a;border-radius:44px;background:linear-gradient(145deg,#171c27,#11151e);box-shadow:inset 0 1px #ffffff0b}.shoulders,.triggers{display:grid;grid-template-columns:1fr 1fr;gap:38px}.shoulder{border-radius:13px;padding:9px;text-align:center}.trigger{margin:10px 0 22px}.key{border:1px solid #3d475a;border-radius:10px;text-align:center;padding:10px 5px;background:#171b25;color:#b7c0d0;font-weight:700}.key.on{background:#2864d9;color:white;border-color:#9abaff;box-shadow:0 0 15px #2864d999;transform:translateY(-1px)}.body-row{display:grid;grid-template-columns:1fr 1fr 1fr;align-items:center;gap:35px}.dpad,.face{display:grid;grid-template-columns:repeat(3,48px);grid-template-rows:repeat(3,48px);gap:4px;justify-content:center}.dpad .key,.face .key{display:flex;align-items:center;justify-content:center;padding:0;border-radius:50%}.dpad .key{border-radius:8px}.up{grid-column:2}.left{grid-column:1;grid-row:2}.down{grid-column:2;grid-row:3}.right{grid-column:3;grid-row:2}.square{grid-column:1;grid-row:2}.triangle{grid-column:2;grid-row:1}.circle{grid-column:3;grid-row:2}.cross{grid-column:2;grid-row:3}.center{display:flex;align-items:center;flex-direction:column;gap:13px}.center-pair{display:flex;gap:9px}.center .key{min-width:64px;padding:8px}.ps{width:45px;height:45px;border-radius:50%!important;display:flex;align-items:center;justify-content:center}.sticks{display:grid;grid-template-columns:1fr 1fr;gap:48px;margin-top:24px}.stick{padding:13px;border-top:1px solid #344057}.stick-title{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-weight:700}.stick-title .key{padding:5px 10px;border-radius:99px}.axis{margin-top:10px}.label{display:flex;justify-content:space-between;color:#c5cede;margin-bottom:5px;font-size:12px}.value{font-family:ui-monospace,monospace;color:#8ab5ff}.track{height:11px;border-radius:10px;background:#10141d;position:relative;overflow:hidden}.zero{position:absolute;left:50%;height:100%;width:1px;background:#cbd5e155}.bar{position:absolute;top:2px;bottom:2px;border-radius:8px}.pos{background:#3b82f6}.neg{background:#b36dff}@media(max-width:620px){body{padding:12px}.controller{padding:16px 10px;border-radius:24px}.body-row{gap:8px}.dpad,.face{grid-template-columns:repeat(3,39px);grid-template-rows:repeat(3,39px)}.sticks{gap:10px}.shoulders,.triggers{gap:12px}}</style></head><body><div class="top"><b>Live controller test</b><span id="status" class="pill">Waiting for controller…</span></div><main class="controller"><div class="shoulders"><div id="b310" class="key shoulder">L1</div><div id="b311" class="key shoulder">R1</div></div><div class="triggers"><div id="l2" class="trigger"></div><div id="r2" class="trigger"></div></div><div class="body-row"><div class="dpad"><div id="bup" class="key up">↑</div><div id="bleft" class="key left">←</div><div id="bdown" class="key down">↓</div><div id="bright" class="key right">→</div></div><div class="center"><div class="center-pair"><div id="b314" class="key">Create</div><div id="b315" class="key">Options</div></div><div id="b316" class="key ps">PS</div><div id="b330" class="key">Touchpad</div></div><div class="face"><div id="b308" class="key square">□</div><div id="b307" class="key triangle">△</div><div id="b305" class="key circle">○</div><div id="b304" class="key cross">×</div></div></div><div class="sticks"><div class="stick"><div class="stick-title"><span>Left stick</span><span id="b317" class="key">L3</span></div><div id="leftAxes"></div></div><div class="stick"><div class="stick-title"><span>Right stick</span><span id="b318" class="key">R3</span></div><div id="rightAxes"></div></div></div></main><script>
const watch=[310,311,314,315,316,317,318,330,304,305,307,308],status=document.querySelector('#status');function stick(v,i=false){let n=Math.abs(v)>255?v/32767:(v-128)/127;if(i)n=-n;return Math.max(-100,Math.min(100,Math.round(n*100)))}function trigger(v){return Math.max(0,Math.min(100,Math.round(v/(v<=255?255:1023)*100)))}function axis(n,v){let w=Math.abs(v)/2,l=v>=0?50:50-w;return `<div class="axis"><div class="label"><span>${n}</span><span class="value">${v>=0?'+':''}${v}</span></div><div class="track"><i class="zero"></i><b class="bar ${v>=0?'pos':'neg'}" style="left:${l}%;width:${w}%"></b></div></div>`}function set(id,on){document.querySelector('#b'+id).classList.toggle('on',on)}async function update(){try{let r=await fetch('/state',{cache:'no-store'}),s=await r.json(),a=s.axes||{},b=s.buttons||{},on=!!s.path;status.textContent=on?'● Reading '+s.path:'No controller input';status.className='pill '+(on?'ok':'');watch.forEach(c=>set(c,b[c]>0));set('up',a[17]===-1||b[544]>0);set('down',a[17]===1||b[545]>0);set('left',a[16]===-1||b[546]>0);set('right',a[16]===1||b[547]>0);document.querySelector('#leftAxes').innerHTML=axis('X',stick(a[0]||0))+axis('Y',stick(a[1]||0,true));document.querySelector('#rightAxes').innerHTML=axis('X',stick(a[3]||0))+axis('Y',stick(a[4]||0,true));document.querySelector('#l2').innerHTML=axis('L2 trigger',trigger(a[2]||0));document.querySelector('#r2').innerHTML=axis('R2 trigger',trigger(a[5]||0));}catch(e){status.textContent='Waiting for test service…';status.className='pill'}}setInterval(update,33);update();
</script></body></html>"""

# Triggers are unidirectional controls: render them above the shoulder buttons
# with a left-to-right 0–100% fill rather than the centred joystick treatment.
PAGE = PAGE.replace(
    "</style>",
    ".controller{display:flex;flex-direction:column}.triggers{order:-1}.trigger .axis-zero{display:none}.trigger .bar{left:0!important;background:#3b82f6}</style>",
)
PAGE = PAGE.replace(
    "</style>",
    """.touch-test{max-width:780px;margin:24px auto 0}.touch-top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}.touch-title{font-size:15px;font-weight:750}.touch-ready{padding:5px 10px;border-radius:99px;border:1px solid #3b4557;background:#171c27;color:#9ba8bd;font-size:12px;white-space:nowrap}.touch-ready.ok{background:#0d3a2a;border-color:#18553e;color:#6cf0a9}.touchpad-shell{position:relative;width:100%;aspect-ratio:16/9;max-height:300px;overflow:hidden;border:1px solid #3d475a;border-radius:26px;background:radial-gradient(circle at 50% 42%,#1b2230 0,#151a24 52%,#11151d 100%);box-shadow:inset 0 1px #ffffff0c,0 12px 34px #00000020}.touchpad-shell:before,.touchpad-shell:after{content:'';position:absolute;background:#7c8aa314}.touchpad-shell:before{width:1px;top:0;bottom:0;left:50%}.touchpad-shell:after{height:1px;left:0;right:0;top:50%}.touch-contact{display:none;position:absolute;z-index:1;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;border:2px solid #c5dcff;background:#3b82f6aa;color:white;align-items:center;justify-content:center;font:bold 12px ui-monospace,monospace;box-shadow:0 0 24px #3b82f6;pointer-events:none}.touch-contact.active{display:flex}.touch-contact.second{background:#b66dffaa;box-shadow:0 0 24px #b66dff}.touch-scale{display:flex;justify-content:space-between;margin-top:7px;color:#717d92;font:11px ui-monospace,monospace}.touch-note{margin-top:5px;color:#8e99ac;font-size:12px}@media(max-width:620px){.touch-top{align-items:flex-start;flex-direction:column}.touchpad-shell{border-radius:18px}}</style>""",
)
PAGE = PAGE.replace(
    "</main><script>",
    """</main><section class="touch-test"><div class="touch-top"><span class="touch-title">Touchpad surface</span><span id="touchStatus" class="touch-ready">Waiting for touchpad…</span></div><div id="touchpadSurface" class="touchpad-shell" aria-label="Live DualSense touchpad visualization"><i id="touchContact0" class="touch-contact">1</i><i id="touchContact1" class="touch-contact second">2</i></div><div class="touch-scale"><span>0, 0</span><span>1920 × 1080</span></div><div id="touchNote" class="touch-note">Touch the controller surface to test one or two contacts.</div></section><script>""",
)
PAGE = PAGE.replace(
    "async function update()",
    "function triggerAxis(n,v){return `<div class=\"axis\"><div class=\"label\"><span>${n}</span><span class=\"value\">${v}%</span></div><div class=\"track\"><b class=\"bar pos\" style=\"width:${v}%\"></b></div></div>`}async function update()",
)
PAGE = PAGE.replace("axis('L2 trigger',trigger(a[2]||0))", "triggerAxis('L2 trigger',trigger(a[2]||0))")
PAGE = PAGE.replace("axis('R2 trigger',trigger(a[5]||0))", "triggerAxis('R2 trigger',trigger(a[5]||0))")
PAGE = PAGE.replace("watch.forEach(c=>set(c,b[c]>0));", "watch.forEach(c=>set(c,b[c]>0));set(330,b[330]>0||b[272]>0);")
PAGE = PAGE.replace(
    "async function update()",
    """function renderTouches(touches,touchPath){const badge=document.querySelector('#touchStatus'),note=document.querySelector('#touchNote');badge.textContent=touchPath?'● Reading '+touchPath:'Touchpad not found';badge.className='touch-ready '+(touchPath?'ok':'');for(let slot=0;slot<2;slot++){const el=document.querySelector('#touchContact'+slot),touch=touches.find(t=>t.slot===slot);el.classList.toggle('active',!!touch);if(touch){el.style.left=(touch.x/1919*100)+'%';el.style.top=(touch.y/1079*100)+'%';el.title='Contact '+(slot+1)+': '+touch.x+', '+touch.y}}note.textContent=touches.length?touches.map(t=>'Contact '+(t.slot+1)+': '+t.x+', '+t.y).join(' · '):'Touch the controller surface to test one or two contacts.'}async function update()""",
)
PAGE = PAGE.replace(
    "watch.forEach(c=>set(c,b[c]>0));",
    "renderTouches(s.touches||[],s.touch_path);watch.forEach(c=>set(c,b[c]>0));",
)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/state":
            path, buttons, axes, touch_path, touches = READER.snapshot_with_touches()
            body = json.dumps(
                {"path": path, "buttons": buttons, "axes": axes, "touch_path": touch_path, "touches": touches}
            ).encode()
            content_type = "application/json"
        else:
            body = PAGE.encode()
            content_type = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        pass


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Allow the local tester to restart immediately after an update."""

    allow_reuse_address = True


if __name__ == "__main__":
    ReusableThreadingHTTPServer(("0.0.0.0", 8505), Handler).serve_forever()
