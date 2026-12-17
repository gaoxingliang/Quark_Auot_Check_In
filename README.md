# 夸克网盘自动签到

![GitHub Actions](https://github.com/gaoxingliang/Quark_Auot_Check_In/actions/workflows/quark_signin.yml/badge.svg) ![CI](https://github.com/gaoxingliang/Quark_Auot_Check_In/actions/workflows/ci.yml/badge.svg)

每天自动领取夸克网盘「成长任务」的签到容量（每天 +20MB 起，连签第 7 天 +100MB）。

**两条路都不需要装 Charles**：优先用浏览器 Cookie（复制一行），Cookie 不灵时再退回抓包 URL。脚本会自动识别你粘贴的是哪一种。

## 方式一：网页 Cookie（推荐）

1. 浏览器打开 <https://pan.quark.cn>，**用账号密码或短信验证码登录**（不要微信扫码，扫码的 Cookie 几分钟就失效）；
2. 登进去后**不要点「退出登录」**，一点就作废；
3. 按 F12 → Network，刷新页面，点任意一个 `drive-pc.quark.cn` 的请求 → Request Headers → 复制整行 `Cookie`；
4. 粘贴运行：

```bash
git clone https://github.com/gaoxingliang/Quark_Auot_Check_In.git
cd Quark_Auot_Check_In

export COOKIE_QUARK="__puus=xxxxx; quark_session=yyyyy"
python3 checkIn_Quark.py
```

手上有 Cookie 但不想设环境变量，也可以直接：

```bash
python3 checkIn_Quark.py --cookie "__puus=xxx; quark_session=yyy"
```

Cookie 里起作用的至少要有 `__puus`（`__pus` 也可以），`quark_session` 建议一起带上；其它字段（`__kp`、`__uid` 之类）多带不影响。

## 方式二：抓包 URL（兜底）

手机上抓 App 的 `growth/info` 请求，复制整段 URL：

```bash
export COOKIE_QUARK="https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?__t=...&kps=...&sign=...&vcode=..."
python3 checkIn_Quark.py
```

**手机端**：装 Charles / Reqable / Stream，开 HTTPS 解密 → 打开夸克 App → 我的 → 容量/签到页 → 找 path 为 `/1/clouddrive/capacity/growth/info` 的请求 → 复制完整 URL。

**电脑端**：夸克网盘 PC 客户端同理，也可以从请求头取三个值自己拼：

| 请求头 | 对应参数 |
| --- | --- |
| `x-u-kps-wg` | `kps` |
| `x-u-sign-wg` | `sign` |
| `x-u-vcode` | `vcode` |

## 输出示例

```
========================================================
账号：账号1（网页 Cookie）
  会员类型   ：NORMAL
  当前总容量 ：6.97 GB
  已用空间   ：2.80 GB
  连签进度   ：3 / 7 天（累计 213 天）
  今日奖励   ：20.00 MB
  上次签到   ：2026-12-17 14:16:52（20.00 MB）
  执行结果   ：✅ 今天已签到，无需重复签到
```

不需要 `pip install`，只用 Python 3.6+ 标准库。

## 两种模式的差别

| | 网页 Cookie | 抓包 URL |
| --- | --- | --- |
| 域名 | `drive-pc.quark.cn` | `drive-m.quark.cn` |
| 鉴权 | Cookie + 固定 `pr=ucpro&fr=pc` | URL 里的 `kps`/`sign`/`vcode`/`ut` 等 |
| 获取成本 | 浏览器 F12 复制一行 | 要装抓包工具、装证书 |
| 有效期 | 通常 2 周 ~ 数月 | 跟随登录态，数周 ~ 数月 |
| 适合 | 日常首选 | Cookie 拿不到或失效时 |

## 关于 URL 模式：为什么必须整段复用

```
GET  https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?<query>
POST https://drive-m.quark.cn/1/clouddrive/capacity/growth/sign?<query>
     body: {"sign_cyclic": true}
```

实测结论：

- `<query>` 里的身份参数构成**长期凭证**，不是一次性 token；
- **少传任何一个都返回 `401 / 31001 require login [guest]`**，所以不能只挑三要素重新拼；
- `sign` 与 `vcode` 绑定，自己刷新 `__t` 时间戳会被判成游客；
- 今天已签时签到接口返回 `400 / 44210 cap_growth_sign_repeat`，脚本识别为「已签过」，不算失败。

App 里的 `kps` 是加密凭证，**不能**直接当网页 Cookie（`__pus` / `__puus`）用，反之亦然——两套体系不通用。

## 多账号

多个凭证用换行、`&&` 或 `$` 分隔：

```bash
export COOKIE_QUARK="__puus=AAA; quark_session=AAA$__puus=BBB; quark_session=BBB"
python3 checkIn_Quark.py
```

单账号失败不影响其他账号；全部成功退出码 `0`，有失败退出码 `1`。

## 凭证失效怎么办

报 `登录态失效（Cookie 过期或被踢下线）… code=31001` 就是凭证过期：退出登录、改密码、长期不用、或点了「退出登录」都会触发。重新登录复制一次 Cookie（或重新抓一次 URL）换掉即可。

## 参数

| 参数 | 说明 |
| --- | --- |
| `-k, --cookie` | 直接指定 Cookie |
| `-u, --url` | 直接指定抓包 URL |
| `--check` | 只查状态，不签到 |
| `--no-cyclic` | 关闭连签模式（默认开启 `sign_cyclic=true`） |
| `--proxy` | 指定代理，如 `http://127.0.0.1:7890`；默认强制直连 |
| `--timeout` | 单次请求超时秒数，默认 15 |
| `--retries` | 网络失败重试次数，默认 3 |
| `--json` | JSON 输出，方便接推送 |

> 默认强制直连，是因为本机开着 Charles（127.0.0.1:8888）时，走系统代理会被中间人劫持，直接报 `CERTIFICATE_VERIFY_FAILED`。

## GitHub Actions 定时签到

`.github/workflows/quark_signin.yml` 已配好每天北京时间 09:00 运行，13:00 再兜底一次。只需要一步：

1. 仓库 **Settings → Secrets and variables → Actions → New repository secret**，名字 `COOKIE_QUARK`，值填 Cookie（`__puus=...; quark_session=...`）或整段 URL，两种都认；
2. 想立刻验证：**Actions → 夸克网盘每日签到 → Run workflow**。

当天所有账号成功后写入日期缓存，13:00 的兜底任务会自动跳过，不会重复签到。

## 本地定时（macOS）

```bash
crontab -e
```

加一行（每天 09:10，日志写到当前目录）：

```
10 9 * * * cd ~/projects/forked/Quark_Auot_Check_In && COOKIE_QUARK="粘贴Cookie或URL" /usr/bin/python3 checkIn_Quark.py >> quark_sign.log 2>&1
```

## 声明

接口为夸克网盘的非公开接口，字段和鉴权规则可能随版本调整；本项目仅用于个人账号的自动签到，请勿用于批量或商业用途。Cookie 与 URL 都等价于登录态，注意不要外泄（不要写进公开仓库）。

## 致谢

接口细节与抓包思路参考了 [Liu8Can/Quark_Auto_Check_In](https://github.com/Liu8Can/Quark_Auto_Check_In) 及其贡献者。

## License

见 [LICENSE](LICENSE)。