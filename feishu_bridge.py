#!/usr/bin/env python3
"""飞书 <-> 云端 AI 智能体 桥。

适用场景：智能体跑在云端、没有对外接收推送的入口，无法被飞书直接回调。
桥跑在任意一台能访问公网的服务器上（海外服务器也可以，飞书长连接是主动连出）：

- 飞书长连接（官方 SDK WebSocket）收消息，落盘 inbox.jsonl
- HTTP 接口给智能体轮询取消息、回复消息（token 鉴权）
- /health 公开探活并返回 latest 消息编号，供事件钩子轻量探活

凭证只从环境变量或同目录 .env 读，绝不写进代码或日志。
"""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
INBOX = BASE / "inbox.jsonl"


def load_env():
    env = dict(os.environ)
    p = BASE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    return env


ENV = load_env()
APP_ID = ENV.get("FEISHU_APP_ID", "")
APP_SECRET = ENV.get("FEISHU_APP_SECRET", "")
BRIDGE_TOKEN = ENV.get("BRIDGE_TOKEN", "")
PORT = int(ENV.get("BRIDGE_PORT", "8765"))
BIND = ENV.get("BRIDGE_BIND", "0.0.0.0")
# 可选：只认某个用户的 open_id，其他人发的消息忽略
OWNER_OPEN_ID = ENV.get("OWNER_OPEN_ID", "")
assert APP_ID and APP_SECRET and BRIDGE_TOKEN, ".env 缺 FEISHU_APP_ID / FEISHU_APP_SECRET / BRIDGE_TOKEN"

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateMessageRequest, CreateMessageRequestBody,
    ReplyMessageRequest, ReplyMessageRequestBody,
)

client = lark.Client.builder().app_id(APP_ID).app_secret(APP_SECRET).build()
lock = threading.Lock()
_counter = 0
_seen = set()


def log(msg):
    print("[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), msg), flush=True)


def on_message(data):
    """lark SDK 回调入参是对象不是 JSON 字符串，必须先 marshal 再 loads，
    直接 json.loads(data) 会抛 TypeError，消息被静默丢掉（实测踩坑）。"""
    global _counter
    try:
        ev = json.loads(data) if isinstance(data, str) else json.loads(lark.JSON.marshal(data))
    except Exception as e:
        log("on_message parse error: %r" % e)
        return
    event = ev.get("event", {})
    msg = event.get("message", {})
    sender = (event.get("sender", {}) or {}).get("sender_id", {}) or {}
    open_id = sender.get("open_id", "")
    if OWNER_OPEN_ID and open_id != OWNER_OPEN_ID:
        log("ignore message from non-owner")
        return
    message_id = msg.get("message_id", "")
    with lock:
        if message_id in _seen:
            return
        _seen.add(message_id)
        _counter += 1
        seq = _counter
    mtype = msg.get("message_type", "")
    content = msg.get("content", "")
    try:
        c = json.loads(content) if content else {}
        text = c.get("text", "") if mtype == "text" else json.dumps(c, ensure_ascii=False)[:2000]
    except Exception:
        text = str(content)[:2000]
    rec = {
        "id": seq,
        "message_id": message_id,
        "open_id": open_id,
        "chat_id": msg.get("chat_id", ""),
        "chat_type": msg.get("chat_type", ""),
        "message_type": mtype,
        "text": text,
        "ts": int(time.time()),
        "replied": False,
    }
    with lock:
        with INBOX.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log("recv id=%d chat=%s type=%s" % (seq, rec["chat_type"], mtype))


def read_inbox(after=0):
    rows = []
    if INBOX.exists():
        for line in INBOX.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("id", 0) > after:
                    rows.append(r)
    return rows


def reply_text(message_id, text):
    body = (ReplyMessageRequestBody.builder()
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .msg_type("text").build())
    r = client.im.v1.message.reply(
        ReplyMessageRequest.builder().message_id(message_id).request_body(body).build())
    return r.success(), r.code, r.msg


def send_text(open_id, text):
    req = (CreateMessageRequest.builder()
           .receive_id_type("open_id")
           .request_body(CreateMessageRequestBody.builder()
                         .receive_id(open_id)
                         .msg_type("text")
                         .content(json.dumps({"text": text}, ensure_ascii=False))
                         .build())
           .build())
    r = client.im.v1.message.create(req)
    return r.success(), r.code, r.msg


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth_ok(self):
        if self.headers.get("X-Bridge-Token", "") == BRIDGE_TOKEN:
            return True
        return self.headers.get("Authorization", "") == "Bearer " + BRIDGE_TOKEN

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            # 公开探活：只暴露最新消息编号，不暴露内容
            self._json(200, {"status": "ok", "latest": _counter})
            return
        if not self._auth_ok():
            self._json(401, {"error": "unauthorized"})
            return
        if path == "/inbox":
            after = 0
            if "?" in self.path:
                for kv in self.path.split("?", 1)[1].split("&"):
                    if kv.startswith("after="):
                        after = int(kv[6:] or 0)
            self._json(200, {"messages": read_inbox(after)})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/reply":
            self._json(404, {"error": "not found"})
            return
        if not self._auth_ok():
            self._json(401, {"error": "unauthorized"})
            return
        n = int(self.headers.get("Content-Length", "0") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            self._json(400, {"error": "bad json"})
            return
        text = req.get("text", "")
        message_id = req.get("message_id", "")
        open_id = req.get("open_id", "")
        if not text:
            self._json(400, {"error": "text required"})
            return
        if message_id:
            ok, code, msg = reply_text(message_id, text)
        elif open_id:
            ok, code, msg = send_text(open_id, text)
        else:
            self._json(400, {"error": "message_id or open_id required"})
            return
        self._json(200 if ok else 502, {"ok": ok, "code": code, "msg": msg})


def main():
    httpd = ThreadingHTTPServer((BIND, PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    log("http api on %s:%d" % (BIND, PORT))
    event_handler = (lark.EventDispatcherHandler.builder("", "")
                     .register_p2_im_message_receive_v1(on_message).build())
    # 注意：DEBUG 日志会把 wss 连接的 access_key/ticket 写进日志，生产保持 WARNING
    cli = lark.ws.Client(APP_ID, APP_SECRET, event_handler=event_handler,
                         log_level=lark.LogLevel.WARNING)
    log("connecting to feishu long connection...")
    cli.start()


if __name__ == "__main__":
    main()
