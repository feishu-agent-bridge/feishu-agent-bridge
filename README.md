# feishu-agent-bridge

把飞书接到跑在云端的 AI 智能体上。**零成本**：免费服务器 + 飞书自建应用 + 本桥。

## 为什么需要桥

飞书机器人收消息靠长连接或 Webhook 回调，都要求接收方能被主动触达。
但很多云端智能体（例如 Muse）没有对外接收推送的入口，飞书消息推不进去。

本桥跑在任意一台能访问公网的服务器上（海外服务器也可以，长连接是主动连出，
飞书官方只要求服务器能访问公网，不限地区）：

```
飞书 App ──长连接──> 桥（免费服务器）──HTTPS──> 云端智能体探活收取
                        ^                            │
                        └────────── 回复 ────────────┘
```

- 飞书长连接收消息，落盘 `inbox.jsonl`
- HTTP 接口给智能体取消息、回复消息（token 鉴权）
- `/health` 公开探活只返回最新消息编号，智能体侧可用事件钩子每 15 秒轻量探活，
  有新消息才唤醒处理，接近秒回且零消息时零消耗

---

## 第一步：申请免费服务器（Altare）

[Altare](https://altare.gg) 免费档：4 GiB 内存、125% CPU、15 GiB 硬盘、1 台服务器，
不绑卡、不用实名、不休眠、无到期日。靠每日签到攒 bolts 积分扩容。

1. 打开 [console.altare.gg](https://console.altare.gg)，用邮箱或 Google 注册登录
2. 手机验证（开机器前必须）：控制台提示绑手机时，按页面指引装 Altare app
   （不在 Google Play 上架，下载入口只在验证页里），登录后点 Link this phone
3. 创建应用：选 Sandbox、Ubuntu 24.04、免费区域（热门区域常无节点，
   创建失败就换区域重试；美国达拉斯、洛杉矶、波特兰、费城，欧洲阿姆斯特丹、布拉格，
   亚太新加坡都是免费区）
4. SSH 登录方式选密钥：本地生成 `ssh-keygen -t ed25519`，把公钥粘进创建页
5. 启动前会要求关联 Discord 账户（送 50 bolts 并开启每日奖励），关联后点启动

> 注意：Altare 条款一人一号，禁止小号重复领免费资源、公开代理、挖矿，违规封号。
> 每日签到奖励必须手动领，脚本/bot 自动刷会被封。

## 第二步：飞书后台配置（五件事缺一不可）

前置：飞书自建应用挂在企业/团队租户下。个人新号要先在飞书 App 里建一个团队
（免费），再进开放平台，否则建不了应用。

在 [飞书开放平台](https://open.feishu.cn/app) 创建企业自建应用后：

1. 应用能力：添加「机器人」
2. 权限管理：开通以应用身份发消息、接收单聊消息等权限
3. 事件与回调：订阅方式选「使用长连接接收事件」
4. 添加事件：`im.message.receive_v1`（接收消息）
5. 版本管理：创建版本并**发布**（草稿状态长连接建不起来，改配置后要重新发布）

注意：这些不是默认开通的，必须手动配。记下 App ID 和 App Secret，
Secret 只出现一次，**不要截图、不要发聊天**，泄露立即重置。

## 第三步：在服务器上部署桥

SSH 登录服务器后：

```bash
mkdir -p ~/feishu-bridge && cd ~/feishu-bridge
# 把本仓库的 feishu_bridge.py、run.sh、.env.example、requirements.txt 放进来
python3 -m venv venv
./venv/bin/pip install -r requirements.txt  # Python 3.10+，实测 Ubuntu 24.04 / Python 3.12
cp .env.example .env
chmod 600 .env
```

编辑 `.env`：

```
FEISHU_APP_ID=cli_xxxxxxxxxxxx
FEISHU_APP_SECRET=你的Secret
BRIDGE_TOKEN=自己生成一串随机字符（openssl rand -hex 24）
BRIDGE_PORT=30827
BRIDGE_BIND=0.0.0.0
OWNER_OPEN_ID=（强烈建议填，填了只认你本人；留空任何人发的消息都会被收）
```

启动（监督脚本保活，崩溃自动拉起）：

```bash
setsid nohup bash run.sh >> supervisor.out 2>&1 < /dev/null &
sleep 8
curl http://127.0.0.1:30827/health
# 期望返回 {"status": "ok", "latest": 0}
```

## 第四步：给桥配固定 HTTPS 地址

智能体在云端，需要一个公网 HTTPS 地址访问桥。Altare 自带：

1. 控制台 → 你的应用 → Network → 添加端口（额外端口 11.25 bolts，
   每日签到约 13~20 bolts，攒一天就够）
2. 给端口加 HTTPS 域名，形如 `你的名字.go.altare.global`，指向桥端口
3. **重启整机**让端口映射生效（官方要求），重启后桥不会自启，
   重新执行第三步的启动命令

验证：浏览器打开 `https://你的域名/health`，返回 `{"status":"ok","latest":0,"latest_ts":0}` 即通。

> 安全：**先配好 HTTPS 域名再对外使用，不要把裸 HTTP 端口暴露公网**——
> 裸端口下 token 和消息内容都是明文。本地验证用 127.0.0.1 即可。

> 桥前面有 Cloudflare，程序化请求可能被 1010 拦截，客户端带浏览器 User-Agent 可绕过。

## 第五步：智能体侧收取与回复

接口：

| 接口 | 鉴权 | 说明 |
|---|---|---|
| `GET /health` | 无 | `{"status":"ok","latest":<最新消息编号>,"latest_ts":<最新消息时间戳>}` |
| `GET /inbox?after=<id>` | token | 取 id 大于 after 的消息 |
| `POST /reply` | token | `{"message_id":"...","text":"..."}` 回复某条；或 `{"open_id":"...","text":"..."}` 主动发 |

鉴权头二选一：`X-Bridge-Token: <token>` 或 `Authorization: Bearer <token>`。

推荐收取方式（接近秒回）：智能体侧用事件钩子每 15 秒探活 `/health` 的 `latest`，
编号变化才唤醒智能体取 `/inbox` 处理并 `/reply` 回复。没消息时零消耗。
没有钩子机制的智能体可退而用定时轮询（1~2 分钟一次）。

Muse 用户：`SKILL.md` 是现成的操作手册，装上即可。

## 部署完成应该是什么样子

1. 飞书里搜你的机器人，发一句「你好」
2. 服务器上 `tail bridge.log` 出现 `recv id=1 chat=p2p type=text`
3. `curl https://你的域名/health` 返回 latest 变为 1
4. 智能体取到消息并回复，飞书里收到回复 —— 闭环完成

## 实测踩坑

- lark SDK 长连接回调入参是**对象不是 JSON 字符串**，直接 `json.loads(data)`
  会抛 TypeError 被吞掉，消息静默丢失。必须 `json.loads(lark.JSON.marshal(data))`。
- 长连接日志级别 WARNING 时连接成功也不出声，排查时临时改 DEBUG，
  但 DEBUG 会把 wss 的 access_key/ticket 写进日志，查完改回。
- 桥重启后编号从 inbox.jsonl 恢复续排；智能体侧判断新消息仍建议结合 latest_ts。
- inbox.jsonl 超过 5 MiB（`INBOX_MAX_BYTES` 可调）自动轮转成 inbox.jsonl.1，只保留一份。
- 沙盒无 systemd，整机停机/重启后桥不自启，需要重新拉起监督脚本。
- 监督脚本启动时一次性导出 `.env`，改 `.env` 后必须重启监督进程本身，
  只杀桥进程新配置不生效。
- 长连接断线重连实测（2026-12-27）：lark SDK 内置重连（随机等待 + 间隔重试）；
  用 hosts 阻断飞书域名模拟启动时连不上，恢复后 60~120 秒内桥未重启自动连上。
  注意沙盒环境 SIGSTOP 不生效、无 iptables/nft，静默断开场景未直接模拟。
- Altare 免费服务器偶发平台侧停机（与空闲暂停设置无关），
  探活失败时先去控制台看应用状态，停了就启动再拉桥。

## 安全

- App Secret、桥 token 只放 `.env`（权限 600），永不进代码、日志、聊天和截图
- 泄露过的 Secret/token 立即在飞书后台重置 / 重新生成
- `/health` 只暴露消息编号，不暴露内容
- `OWNER_OPEN_ID` **务必填**：填上后只认主人，其他人消息忽略；留空等于对所有人开放，启动日志会打警告
- 不要裸暴露 HTTP 端口，先配 HTTPS 域名再对外（见第四步）

## 许可证

MIT，见 [LICENSE](LICENSE)。
