---
name: feishu_bridge
description: 飞书桥接呆呆：通过 Altare 服务器上的桥收发飞书机器人消息。主人在飞书给 <你的机器人名> 发消息时使用。
---

# 飞书桥

架构：飞书自建应用 <你的机器人名> → 长连接 → Altare 服务器 agent-server（达拉斯）上的桥程序 → HTTPS 固定地址 <你的桥域名> → 呆呆轮询/钩子收取。

## 命令

客户端：`python3 ~/workspace/custom-connectors/custom.feishu-bridge/bin/bridge.py <命令>`

- `health`：探活，返回 status 和 latest（最新消息编号，桥重启后从 0 重新计数）
- `inbox`：取全部已收消息（id、message_id、open_id、chat_id、text、ts）
- `reply <message_id> "<文本>"`：回复某条消息（注意参数是 message_id 不是 chat_id）

token 经安全存储代理注入，客户端必须带浏览器 User-Agent，否则被 Cloudflare 1010 拦截（已内置）。

## 自动收取

事件钩子 `feishu-new-message` 每 15 秒探活 /health 的 latest，变化才唤醒呆呆处理回复。状态文件 `~/workspace/goals/goal-2/hidden_files/feishu-last-id.txt` 记录已处理最大 id；桥重启 id 重新计数，靠 ts 判断新消息。

## 故障排查

- inbox 空但主人发了：先看 /health latest 是否变化；不变说明长连接断了或桥没跑。
- 502：桥进程没跑。沙盒无 systemd，整机停机/重启后桥不自启。去 Altare 控制台网页终端 `cd ~/feishu-bridge && setsid nohup bash run.sh >> supervisor.out 2>&1 < /dev/null &` 拉起。注意 run.sh 启动时一次性导出 .env，改 .env 必须重启监督进程本身。
- on_message 解析：lark SDK 回调入参是对象不是 JSON 字符串，必须 `json.loads(lark.JSON.marshal(data))`，已修。
- DEBUG 日志会把 wss access_key/ticket 写进 bridge.log，平时保持 WARNING。
- 只认主人本人 open_id，其他人消息忽略并报告。
- 飞书 App Secret、桥 token 永不进聊天、不截图、不存记忆。
