---
name: feishu_bridge
description: 飞书桥：通过服务器上的桥收发飞书机器人消息。主人在飞书给 <你的机器人名> 发消息时使用。
---

# 飞书桥

架构：飞书自建应用 <你的机器人名> → 长连接 → 服务器（任意能访问公网的机器，海外也可以）上的桥程序 → HTTPS 固定地址 <你的桥域名> → 智能体轮询/钩子收取。

## 接口

桥 token 放在智能体侧的安全存储里，请求时注入，不要写进文件或聊天。
客户端请求需带浏览器 User-Agent（桥前面若有 Cloudflare，程序化请求可能被 1010 拦截）。

- `GET /health`：探活（无需鉴权），返回 status、latest（最新消息编号）、latest_ts（最新消息时间戳）
- `GET /inbox?after=<id>`：取 id 大于 after 的消息（id、message_id、open_id、chat_id、text、ts），鉴权头 `Authorization: Bearer <token>` 或 `X-Bridge-Token: <token>`
- `POST /reply`：`{"message_id":"...","text":"..."}` 回复某条消息（注意是 message_id 不是 chat_id）；或 `{"open_id":"...","text":"..."}` 主动发

## 自动收取

推荐：事件钩子每 15 秒探活 /health 的 latest，变化才唤醒智能体取 /inbox 处理回复；
没有钩子机制就定时轮询（1~2 分钟）。状态文件记录已处理最大 id（路径自定，
例如智能体工作区下的 `feishu-last-id.txt`）；桥重启后编号从 inbox.jsonl 恢复续排，
仍建议结合 ts 判断新消息。

## 故障排查

- inbox 空但主人发了：先看 /health latest 是否变化；不变说明长连接断了或桥没跑。
- 502：桥进程没跑。无 systemd 的沙盒整机停机/重启后桥不自启，去服务器终端
  `cd ~/feishu-bridge && setsid nohup bash run.sh >> supervisor.out 2>&1 < /dev/null &` 拉起。
  注意 run.sh 启动时一次性导出 .env，改 .env 必须重启监督进程本身。
- on_message 解析：lark SDK 回调入参是对象不是 JSON 字符串，必须
  `json.loads(lark.JSON.marshal(data))`，已修。
- DEBUG 日志会把 wss access_key/ticket 写进 bridge.log，平时保持 WARNING。
- `OWNER_OPEN_ID` 务必填：留空时任何人给机器人发消息都会被收进来，启动日志会打警告。
- 飞书 App Secret、桥 token 永不进聊天、不截图、不存记忆。
