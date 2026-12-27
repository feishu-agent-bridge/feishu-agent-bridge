# feishu-agent-bridge

把飞书接到跑在云端的 AI 智能体上。

## 为什么需要桥

飞书机器人收消息靠长连接或 Webhook 回调，都要求接收方能被主动触达。
但很多云端智能体（例如 Muse）没有对外接收推送的入口，飞书消息推不进去。

本桥跑在任意一台能访问公网的服务器上（海外服务器也可以，长连接是主动连出，
飞书官方只要求服务器能访问公网，不限地区）：

```
飞书 App ──长连接──> 桥（你的服务器）──HTTPS──> 云端智能体轮询/探活收取
                        ^                            │
                        └────────── 回复 ────────────┘
```

- 飞书长连接收消息，落盘 `inbox.jsonl`
- HTTP 接口给智能体取消息、回复消息（token 鉴权）
- `/health` 公开探活只返回最新消息编号，智能体侧可用事件钩子每 15 秒轻量探活，
  有新消息才唤醒处理，接近秒回且零消息时零消耗

## 飞书后台配置（五件事缺一不可）

在 [飞书开放平台](https://open.feishu.cn/app) 创建企业自建应用后：

1. 应用能力：添加「机器人」
2. 权限管理：开通以应用身份发消息、接收单聊消息等权限
3. 事件与回调：订阅方式选「使用长连接接收事件」
4. 添加事件：`im.message.receive_v1`（接收消息）
5. 版本管理：创建版本并**发布**（草稿状态长连接建不起来，改配置后要重新发布）

注意：这些不是默认开通的，必须手动配。

## 部署

```bash
pip install lark-oapi
cp .env.example .env   # 填 FEISHU_APP_ID / FEISHU_APP_SECRET / BRIDGE_TOKEN
chmod 600 .env
python3 feishu_bridge.py
```

`BRIDGE_TOKEN` 自己生成一串随机字符（如 `openssl rand -hex 24`），
智能体侧调用接口时带上。给桥配一个 HTTPS 域名（反向代理或云厂商端口映射均可）。

无 systemd 的沙盒环境可用监督脚本保活，见 `run.sh`。
注意：监督脚本启动时一次性导出 `.env`，改 `.env` 后必须重启监督进程本身，
只杀桥进程新配置不生效。

## 接口

| 接口 | 鉴权 | 说明 |
|---|---|---|
| `GET /health` | 无 | `{"status":"ok","latest":<最新消息编号>}` |
| `GET /inbox?after=<id>` | token | 取 id 大于 after 的消息 |
| `POST /reply` | token | `{"message_id":"...","text":"..."}` 回复某条；或 `{"open_id":"...","text":"..."}` 主动发 |

鉴权头二选一：`X-Bridge-Token: <token>` 或 `Authorization: Bearer <token>`。
若桥前面有 Cloudflare，程序化请求可能被 1010 拦截，客户端带浏览器 User-Agent 可绕过。

## 实测踩坑

- lark SDK 长连接回调入参是**对象不是 JSON 字符串**，直接 `json.loads(data)`
  会抛 TypeError 被吞掉，消息静默丢失。必须 `json.loads(lark.JSON.marshal(data))`。
- 长连接日志级别 WARNING 时连接成功也不出声，排查时临时改 DEBUG，
  但 DEBUG 会把 wss 的 access_key/ticket 写进日志，查完改回。
- 桥重启后消息编号从 1 重新计数，智能体侧判断新消息要结合时间戳。
- 只认主人：`.env` 里设 `OWNER_OPEN_ID` 后，其他人发的消息直接忽略。

## 安全

- App Secret、桥 token 只放 `.env`（权限 600），永不进代码、日志、聊天和截图
- 泄露过的 Secret/token 立即在飞书后台重置 / 重新生成
- `/health` 只暴露消息编号，不暴露内容

## 智能体侧 skill

`SKILL.md` 是给 Muse 的操作手册，可按需改给其他智能体。
