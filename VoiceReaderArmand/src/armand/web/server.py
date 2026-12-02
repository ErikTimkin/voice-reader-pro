from __future__ import annotations

import hmac
from collections.abc import Callable

from aiohttp import web

from armand.queue import SpeechQueue


INDEX_HTML = r'''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Voice Reader Armand</title><style>
:root{color-scheme:dark;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#090b10;color:#f4f6fb}
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(ellipse at 50% -15%,#24324c 0,transparent 58%),#090b10;padding:32px 16px}
main{max-width:760px;margin:0 auto}.top{display:flex;align-items:center;gap:14px;margin:16px 0 28px}.mark{width:46px;height:46px;border-radius:15px;background:linear-gradient(145deg,#8bafff,#536fe0);display:grid;place-items:center;font-size:23px;box-shadow:0 10px 30px #4e72d044}.muted{color:#8e9aaf}.panel{background:#121722d9;border:1px solid #293346;border-radius:22px;padding:22px;box-shadow:0 18px 55px #0005;margin-bottom:16px}.compose-tools{display:flex;gap:8px;align-items:center;margin-top:8px}.compose-tools button{padding:7px 12px;font-size:13px}.compose-hint{font-size:12px;color:#8290a6;margin-left:auto}textarea{width:100%;min-height:145px;resize:vertical;border:1px solid #303b50;background:#0d121c;color:#f4f6fb;border-radius:14px;padding:15px;font:inherit;outline:none}textarea:focus{border-color:#7899ef}button,select{border:1px solid #34425d;background:#202b40;color:#fff;border-radius:12px;padding:11px 16px;font:inherit;cursor:pointer}button.primary{background:#6384e8;border-color:#7897f5;font-weight:650}button:disabled{opacity:.5;cursor:default}.actions{display:flex;gap:10px;justify-content:space-between;align-items:center;margin-top:12px;flex-wrap:wrap}.item{padding:14px 0;border-bottom:1px solid #273143;line-height:1.5}.item:last-child{border:0}.pill{font-size:12px;color:#a8b7d4;background:#202b40;border-radius:99px;padding:4px 9px}.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.status{font-size:13px;color:#9eb0ca}.empty{padding:20px 0;color:#8290a6;text-align:center}
</style></head><body><main><div class="top"><div class="mark">◖♪</div><div><h2 style="margin:0 0 4px">Voice Reader <span style="color:#91abff">Armand</span></h2><div class="muted">Отправляй текст — бот озвучит его в голосовом канале · TTS powered by TeraTTSv2 by TeraSpace</div></div></div>
<section class="panel"><div class="row" style="justify-content:space-between;margin-bottom:12px"><b>Новое сообщение</b><span id="status" class="status">Проверяю подключение…</span></div><textarea id="message" maxlength="1500" placeholder="Напиши текст для озвучивания…" aria-label="Текст для озвучивания"></textarea><div class="compose-tools"><button type="button" id="pasteText">Вставить</button><button type="button" id="copyText">Копировать</button><span class="compose-hint">Ctrl+V — вставить · Ctrl+C — копировать</span></div><div class="actions"><div class="row"><select id="voice"><option value="ru_m5">Русский мужской</option><option value="eng_m4">Мужской с иностранным акцентом</option></select><span id="counter" class="muted">0 / 1500</span></div><button id="send" class="primary">Отправить ↗</button></div><div id="error" class="status" style="color:#ff9292;margin-top:10px"></div></section>
<section class="panel"><div class="row" style="justify-content:space-between"><b>Очередь воспроизведения</b><div class="row"><span id="count" class="pill">0 в очереди</span><button id="clear">Очистить</button></div></div><div id="queue"><div class="empty">Очередь пока пуста</div></div></section>
<section class="panel"><div class="row" style="justify-content:space-between"><b>Звук и музыка</b><button id="reloadMusic">Перезагрузить music/background.mp3</button></div><div style="margin-top:16px"><label class="muted">Громкость музыки <span id="musicVal">32%</span></label><input id="musicVol" type="range" min="0" max="200" value="32" style="width:100%"><label class="muted">Громкость голоса <span id="speechVal">100%</span></label><input id="speechVol" type="range" min="0" max="200" value="100" style="width:100%"><label class="muted">Музыка во время речи <span id="duckVal">22%</span></label><input id="duck" type="range" min="0" max="100" value="22" style="width:100%"><div class="actions"><span class="status" id="audioMessage">Настройки применяются к текущему воспроизведению</span><button id="saveAudio">Применить звук</button></div></div></section></main>
<script>
const $=id=>document.getElementById(id), msg=$('message');
msg.addEventListener('input',()=> $('counter').textContent=msg.value.length+' / 1500');
async function pasteText(){
  msg.focus();
  try{
    if(!navigator.clipboard||!navigator.clipboard.readText)throw new Error('clipboard unavailable');
    const clip=await navigator.clipboard.readText();
    const start=msg.selectionStart??msg.value.length, end=msg.selectionEnd??start;
    msg.setRangeText(clip,start,end,'end');
    msg.dispatchEvent(new Event('input',{bubbles:true}));
    $('error').textContent='';
  }catch(e){
    $('error').textContent='Браузер не дал доступ к буферу. Нажми Ctrl+V в поле текста или разреши доступ к буферу обмена.';
  }
}
async function copyText(){
  msg.focus();
  const selected=msg.value.slice(msg.selectionStart??0,msg.selectionEnd??msg.value.length);
  const textToCopy=selected||msg.value;
  if(!textToCopy){$('error').textContent='Пока нечего копировать';return;}
  try{
    if(navigator.clipboard&&navigator.clipboard.writeText)await navigator.clipboard.writeText(textToCopy);
    else throw new Error('clipboard unavailable');
    $('error').textContent='Текст скопирован';
  }catch(e){
    msg.select();
    const ok=document.execCommand('copy');
    $('error').textContent=ok?'Текст скопирован':'Не удалось скопировать: выдели текст и нажми Ctrl+C';
  }
}
$('pasteText').addEventListener('click',pasteText);
$('copyText').addEventListener('click',copyText);
async function refresh(){try{const r=await fetch('/api/status');const s=await r.json();$('status').textContent=s.discord_connected?'Бот подключён':'Ожидание подключения бота';if(!window.audioControlsLoaded){for(const [id,key] of [['musicVol','music_volume'],['speechVol','speech_volume'],['duck','duck_ratio']]){if(s[key]!==undefined){$(id).value=Math.round(s[key]*100);$(id.replace('Vol','Val').replace('duck','duckVal')).textContent=$(id).value+'%'}}window.audioControlsLoaded=true}const q=await (await fetch('/api/queue')).json();$('count').textContent=q.pending+' в очереди';const rows=[];if(q.active)rows.push('<div class="item"><span class="pill">Сейчас звучит</span><div>'+escapeHtml(q.active.text)+'</div></div>');for(const item of q.items)rows.push('<div class="item"><span class="pill">Ожидает</span><div>'+escapeHtml(item.text)+'</div></div>');$('queue').innerHTML=rows.length?rows.join(''):'<div class="empty">Очередь пока пуста</div>'}catch(e){$('status').textContent='Нет соединения с приложением'}}
function escapeHtml(v){return v.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
$('send').onclick=async()=>{const text=msg.value.trim();if(!text)return;$('send').disabled=true;$('error').textContent='';try{const r=await fetch('/api/messages',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,voice_style:$('voice').value})});const d=await r.json();if(!r.ok)throw new Error(d.error||'Не удалось отправить');msg.value='';$('counter').textContent='0 / 1500';await refresh()}catch(e){$('error').textContent=e.message}finally{$('send').disabled=false}};
msg.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('send').click()}});
$('clear').onclick=async()=>{await fetch('/api/queue',{method:'DELETE'});await refresh()};
for(const [slider,label,suffix] of [['musicVol','musicVal','%'],['speechVol','speechVal','%'],['duck','duckVal','%']])$(slider).addEventListener('input',()=>$(label).textContent=$(slider).value+suffix);
$('saveAudio').onclick=async()=>{const p={music_volume:Number($('musicVol').value)/100,speech_volume:Number($('speechVol').value)/100,duck_ratio:Number($('duck').value)/100};const r=await fetch('/api/audio',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});const d=await r.json();$('audioMessage').textContent=r.ok?'Настройки применены':(d.error||'Ошибка настройки')};
$('reloadMusic').onclick=async()=>{const r=await fetch('/api/music/reload',{method:'POST'});const d=await r.json();$('audioMessage').textContent=r.ok?'Музыка перезапущена':(d.error||'Не удалось загрузить музыку')};
refresh();setInterval(refresh,2500);
</script></body></html>'''


def create_app(
    queue: SpeechQueue,
    status_provider: Callable[[], dict] | None = None,
    audio_update: Callable[[dict], None] | None = None,
    music_reload: Callable[[], None] | None = None,
    default_voice_style: str = "ru_m5",
    access_token: str | None = None,
) -> web.Application:
    app = web.Application(client_max_size=16 * 1024)

    @web.middleware
    async def access_control(request: web.Request, handler):
        if access_token is None:
            return await handler(request)
        supplied = request.query.get("access", "")
        if request.path == "/" and supplied and hmac.compare_digest(supplied, access_token):
            response = web.HTTPFound("/")
            response.set_cookie(
                "armand_session", access_token, httponly=True,
                secure=(request.secure or request.headers.get("X-Forwarded-Proto") == "https"),
                samesite="Strict", max_age=12 * 60 * 60,
                path="/",
            )
            raise response
        cookie = request.cookies.get("armand_session", "")
        if not cookie or not hmac.compare_digest(cookie, access_token):
            if request.path.startswith("/api/"):
                return web.json_response({"error": "Требуется доступ по персональной ссылке"}, status=401)
            return web.Response(text="Доступ закрыт. Откройте персональную ссылку от владельца приложения.", status=401)
        return await handler(request)

    if access_token is not None:
        app.middlewares.append(access_control)

    async def index(_: web.Request) -> web.Response:
        page = INDEX_HTML
        if default_voice_style == "eng_m4":
            page = page.replace('value="eng_m4">', 'value="eng_m4" selected>')
            page = page.replace('value="ru_m5" selected>', 'value="ru_m5">')
        return web.Response(text=page, content_type="text/html")

    async def status(_: web.Request) -> web.Response:
        extra = status_provider() if status_provider else {}
        return web.json_response({"ok": True, "discord_connected": bool(extra.get("discord_connected", False)), **extra})

    async def get_queue(_: web.Request) -> web.Response:
        return web.json_response(await queue.snapshot())

    async def post_message(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except (ValueError, TypeError):
            return web.json_response({"error": "Ожидается JSON с полем text"}, status=400)
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            return web.json_response({"error": "Поле text обязательно и должно быть строкой"}, status=400)
        try:
            item = await queue.put(payload["text"], str(payload.get("voice_style", default_voice_style)))
        except OverflowError as exc:
            return web.json_response({"error": str(exc)}, status=429)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"ok": True, "id": item.id}, status=201)

    async def clear_queue(_: web.Request) -> web.Response:
        cleared = await queue.clear_pending()
        return web.json_response({"ok": True, "cleared": cleared})

    async def update_audio(request: web.Request) -> web.Response:
        if audio_update is None:
            return web.json_response({"error": "Аудиоконтроль недоступен"}, status=503)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Ожидается объект JSON")
            values = {key: float(payload[key]) for key in ("music_volume", "speech_volume", "duck_ratio")}
            audio_update(values)
        except (ValueError, TypeError, KeyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    async def reload_music(_: web.Request) -> web.Response:
        if music_reload is None:
            return web.json_response({"error": "Перезагрузка музыки недоступна"}, status=503)
        try:
            music_reload()
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"ok": True})

    app.router.add_get("/", index)
    app.router.add_get("/api/status", status)
    app.router.add_get("/api/queue", get_queue)
    app.router.add_post("/api/messages", post_message)
    app.router.add_delete("/api/queue", clear_queue)
    app.router.add_post("/api/audio", update_audio)
    app.router.add_post("/api/music/reload", reload_music)
    return app
