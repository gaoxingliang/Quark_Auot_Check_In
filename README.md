# 夸克网盘自动签到

![GitHub Actions](https://github.com/gaoxingliang/Quark_Auot_Check_In/actions/workflows/quark_signin.yml/badge.svg) ![CI](https://github.com/gaoxingliang/Quark_Auot_Check_In/actions/workflows/ci.yml/badge.svg)

每天自动领取夸克网盘「成长任务」的签到容量（每天 +20MB 起，连签第 7 天 +100MB）。

**只需要粘贴一个 URL**，不用分开填 kps / sign / vcode。

## 快速开始

```bash
git clone https://github.com/gaoxingliang/Quark_Auot_Check_In.git
cd Quark_Auot_Check_In

# 把抓包得到的完整 URL 贴进环境变量
export COOKIE_QUARK="https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?__t=...&kps=...&sign=...&vcode=..."

python3 checkIn_Quark.py
```

输出示例：

```
========================================================
账号：账号1
  会员类型   ：NORMAL
  当前总容量 ：6.97 GB
  已用空间   ：2.80 GB
  连签进度   ：3 / 7 天（累计 213 天）
  今日奖励   ：20.00 MB
  上次签到   ：2026-12-17 14:16:52（20.00 MB）
  执行结果   ：✅ 今天已签到，无需重复签到
```

不需要 `pip install`，只用 Python 3.6+ 标准库。

## 怎么拿到那个 URL

**手机端**

1. 手机装好 Charles / Reqable / Stream 之类的抓包工具，开启 HTTPS 解密；
2. 打开夸克 App → 我的 → 容量 / 签到页；
3. 在抓包记录里找 host 为 `drive-member.quark.cn`、path 为 `/1/clouddrive/capacity/growth/info` 的请求；
4. 复制**完整 URL**（含 `?` 后面全部参数），粘贴到 `COOKIE_QUARK`。

**电脑端**

装夸克网盘 PC 客户端，同样抓这个请求。也可以从请求头里取三个值，自己拼成 URL：

| 请求头 | 对应参数 |
| --- | --- |
| `x-u-kps-wg` | `kps` |
| `x-u-sign-wg` | `sign` |
| `x-u-vcode` | `vcode` |

> 也可以直接把整段 URL 作为参数跑一次，不设环境变量：
> `python3 checkIn_Quark.py --url "https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?..."`

## 为什么是「整段 URL 直接用」

夸克 App 的签到接口不用 Cookie，而是签名凭证：

```
GET  https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?<query>
POST https://drive-m.quark.cn/1/clouddrive/capacity/growth/sign?<query>
     body: {"sign_cyclic": true}
```

`<query>` 里除了 `kps`（加密登录凭证）、`sign`（凭证签名）、`vcode`（签名绑定值），
还有 `ut`、`uc_param_str` 等身份参数。实测结论：

- 这些参数构成**长期凭证**，有效期跟随登录态（通常数周到数月），不是一次性 token；
- **少传任何一个都会 `401 / 31001 require login [guest]`**，所以只能整段复用，不能只保留三要素重新拼；
- `sign` 与 `vcode` 绑定，自己刷新 `__t` 时间戳会被判成游客；
- 今天已签时签到接口返回 `400 / 44210 cap_growth_sign_repeat`，脚本识别为「已签过」，不算失败。

因此脚本对 URL 是**原样复用、绝不改写**。

## 多账号

多个 URL 用换行、`&&` 或 `$` 分隔：

```bash
export COOKIE_QUARK="https://drive-m.quark.cn/...kps=AAA...$https://drive-m.quark.cn/...kps=BBB..."
python3 checkIn_Quark.py
```

单账号失败不影响其他账号；全部成功退出码 `0`，有失败退出码 `1`。

## 凭证失效

报 `登录态失效（code=31001）` 就是凭证过期了（退出登录、改密码、长期不用都会触发），重新抓一次 URL 换掉即可。

## 参数

| 参数 | 说明 |
| --- | --- |
| `-u, --url` | 直接指定 URL（优先于环境变量），多个用 `$` 或换行分隔 |
| `--check` | 只查状态，不签到 |
| `--no-cyclic` | 关闭连签模式（默认开启 `sign_cyclic=true`） |
| `--proxy` | 指定代理，如 `http://127.0.0.1:7890`；默认强制直连 |
| `--timeout` | 单次请求超时秒数，默认 15 |
| `--retries` | 网络失败重试次数，默认 3 |
| `--json` | JSON 输出，方便接推送 |

> 默认强制直连，是因为本机开着 Charles（127.0.0.1:8888）时，走系统代理会被中间人劫持，
> 直接报 `CERTIFICATE_VERIFY_FAILED`。

## GitHub Actions 定时签到

`.github/workflows/quark_signin.yml` 已配置好每天北京时间 09:00 和 13:00（兜底）运行，只需要做一件事：

1. 在仓库 **Settings → Secrets and variables → Actions** 新建 Secret，名字 `COOKIE_QUARK`，值就是那个完整 URL；
2. 想立刻验证：**Actions → 夸克网盘每日签到 → Run workflow**。

当天所有账号成功后写入日期缓存，13:00 的兜底任务会自动跳过，不会重复签到。

## 本地定时（macOS）

```bash
crontab -e
```

加一行（每天 09:10，日志写到当前目录）：

```
10 9 * * * cd ~/projects/forked/Quark_Auot_Check_In && COOKIE_QUARK="粘贴你的URL" /usr/bin/python3 checkIn_Quark.py >> quark_sign.log 2>&1
```

## 声明

接口为夸克 App 的非公开接口，字段和签名规则可能随版本调整；本项目仅用于个人账号的自动签到，请勿用于批量或商业用途。凭证等价于登录态，注意不要外泄（不要写进公开仓库）。

## 致谢

接口细节与抓包思路参考了 [Liu8Can/Quark_Auto_Check_In](https://github.com/Liu8Can/Quark_Auto_Check_In) 及其贡献者。

## License

见 [LICENSE](LICENSE)。