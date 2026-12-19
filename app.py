
import os
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

rooms = {}
lock = threading.Lock()

HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QuizRoom</title>
<style>
* { box-sizing: border-box; }
body {
  margin: 0; background: #10131d; color: #eef0f7;
  font: 16px system-ui, sans-serif;
}
main { max-width: 720px; margin: 8vh auto; padding: 24px; }
h1 { font-size: 40px; margin-bottom: 8px; }
p { color: #a7adbd; }
section {
  background: #1b2030; padding: 24px;
  border-radius: 20px; margin: 20px 0;
}
input, button {
  font: inherit; border-radius: 10px;
  padding: 14px; margin: 6px 0;
}
input {
  width: 100%; background: #121622;
  border: 1px solid #3b4255; color: white;
}
button {
  background: #a99bff; color: #161320;
  font-weight: 700; border: 0; cursor: pointer;
}
button:disabled { opacity: .4; cursor: default; }
#buzz {
  width: 100%; height: 150px;
  font-size: 32px; background: #f2bf6e;
}
#players { line-height: 2; }
#status { color: #a99bff; }
</style>
</head>
<body>
<main>
<h1>QuizRoom</h1>
<p>Онлайн-викторина для друзей</p>
<section id="lobby">
  <input id="name" placeholder="Твой ник" maxlength="24">
  <button onclick="enter(true)">Создать комнату</button>
  <input id="code" placeholder="Код комнаты" maxlength="8">
  <button onclick="enter(false)">Подключиться</button>
</section>
<section id="game" hidden>
  <h2 id="room"></h2>
  <p id="players"></p>
  <button id="buzz" onclick="action('buzz')">ОТВЕТИТЬ</button>
  <h2 id="winner"></h2>
  <button id="reset" onclick="action('reset')" hidden>
    Сбросить кнопку
  </button>
  <button onclick="copyInvite()">Скопировать приглашение</button>
  <button onclick="leave()">Выйти</button>
</section>
<p id="status"></p>
</main>
<script>
const $ = id => document.getElementById(id);
let session = null;
let busy = false;

$("code").value =
  new URLSearchParams(location.search).get("room") || "";

async function api(data) {
  const started = performance.now();
  const response = await fetch("/api", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  $("status").textContent =
    "Сервер отвечает · " +
    Math.round(performance.now()-started) + " мс";
  return result;
}

async function enter(create) {
  try {
    session = await api({
      action: create ? "create" : "join",
      name: $("name").value,
      code: $("code").value.trim().toUpperCase()
    });
    $("lobby").hidden = true;
    $("game").hidden = false;
    $("room").textContent = "Комната " + session.code;
    $("reset").hidden = !session.host;
    await action("state");
  } catch(e) { $("status").textContent = e.message; }
}

async function action(type) {
  if (!session || busy) return;
  busy = true;
  try {
    const s = await api({...session, action: type});
    $("players").textContent =
      "Игроки: " + s.players.join(", ");
    $("winner").textContent =
      s.winner ? "Первый: " + s.winner : "Ожидаем ответа";
    $("buzz").disabled = !!s.winner || session.host;
  } catch(e) {
    $("status").textContent = "Нет связи: " + e.message;
  } finally { busy = false; }
}

async function copyInvite() {
  const url = new URL(location.href);
  url.searchParams.set("room", session.code);
  try {
    await navigator.clipboard.writeText(url.href);
    $("status").textContent = "Приглашение скопировано";
  } catch {
    prompt("Скопируй ссылку:", url.href);
  }
}

async function leave() {
  try { await action("leave"); } finally {
    session = null;
    $("game").hidden = true;
    $("lobby").hidden = false;
  }
}
setInterval(() => action("state"), 800);
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def reply(self, result, status=200):
        self.send_data(
            status,
            json.dumps(result, ensure_ascii=False).encode(),
            "application/json; charset=utf-8"
        )

    def do_GET(self):
        self.send_data(
            200, HTML.encode(), "text/html; charset=utf-8"
        )

    def do_POST(self):
        try:
            if self.path != "/api":
                return self.reply({"error": "Не найдено"}, 404)

            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError("Недопустимый запрос")

            data = json.loads(self.rfile.read(size))
            op = data.get("action")
            code = data.get("code", "")
            token = data.get("token", "")

            with lock:
                if op in ("create", "join"):
                    name = str(data.get("name", "")).strip()[:24]
                    if not name:
                        raise ValueError("Введи ник")

                    token = secrets.token_urlsafe(24)

                    if op == "create":
                        if len(rooms) >= 100:
                            raise ValueError("Сервер заполнен")
                        code = secrets.token_hex(4).upper()
                        while code in rooms:
                            code = secrets.token_hex(4).upper()
                        rooms[code] = {
                            "host": token,
                            "players": {},
                            "winner": None
                        }

                    if code not in rooms:
                        raise ValueError("Комната не найдена")
                    room = rooms[code]

                    if len(room["players"]) >= 20:
                        raise ValueError("Комната заполнена")

                    room["players"][token] = name
                    return self.reply({
                        "code": code,
                        "token": token,
                        "host": token == room["host"]
                    })

                room = rooms.get(code)
                if not room or token not in room["players"]:
                    raise ValueError("Подключись к комнате заново")

                host = token == room["host"]

                if op == "buzz" and not host:
                    if room["winner"] is None:
                        room["winner"] = room["players"][token]
                elif op == "reset" and host:
                    room["winner"] = None
                elif op == "leave":
                    del room["players"][token]
                    if host or not room["players"]:
                        del rooms[code]
                elif op != "state":
                    raise ValueError("Действие недоступно")

                self.reply({
                    "players": list(room["players"].values()),
                    "winner": room["winner"]
                })

        except (ValueError, TypeError, KeyError) as e:
            self.reply({"error": str(e)}, 400)


ThreadingHTTPServer(
    ("0.0.0.0", int(os.environ.get("PORT", 8000))),
    Handler
).serve_forever()
