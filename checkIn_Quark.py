#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
夸克网盘自动签到（成长任务 / 容量领取）

只需粘贴一个 URL
----------------
把抓包得到的 growth/info 完整 URL 填到环境变量 COOKIE_QUARK（或命令行 --url），
脚本会自动完成「查询状态 → 未签到则签到 → 回读最新容量」。

    export COOKIE_QUARK="https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?__t=..."
    python3 checkIn_Quark.py

多账号：多个 URL 用换行、&& 或 $ 分隔，例如 COOKIE_QUARK="url1$url2"。

原理
----
夸克 App 的签到接口不用 Cookie，而是「签名凭证」鉴权：

    GET  https://drive-m.quark.cn/1/clouddrive/capacity/growth/info?<query>
    POST https://drive-m.quark.cn/1/clouddrive/capacity/growth/sign?<query>
         body: {"sign_cyclic": true}

<query> 里的 kps（加密登录凭证）、sign（凭证签名）、vcode（签名绑定值）以及
ut、uc_param_str 等身份参数共同构成长期凭证，有效期跟随登录态（通常数周到数月）。
几个实测要点，决定了本脚本为什么「原样复用 URL、绝不改写」：

1. 参数必须整段沿用抓包结果，少传任意一个都会返回 401 / 31001 require login [guest]；
2. sign 与 vcode 绑定，自己刷新 __t 时间戳会被判成游客；
3. 今天已签时签到接口返回 400 / 44210 cap_growth_sign_repeat，属正常状态而非错误。

抓包方法
--------
1. 手机端：打开夸克 App → 我的 → 容量/签到页，在 Charles / Reqable / Stream 里
   找到 path 为 /1/clouddrive/capacity/growth/info 的请求，复制完整 URL。
2. 电脑端：夸克网盘 PC 客户端，同上；也可从请求头取
   x-u-kps-wg → kps、x-u-sign-wg → sign、x-u-vcode → vcode。

仅依赖 Python 3.6+ 标准库，无需安装任何第三方包。
"""

import argparse
import gzip
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

INFO_HOST = "https://drive-m.quark.cn"
INFO_PATH = "/1/clouddrive/capacity/growth/info"
SIGN_PATH = "/1/clouddrive/capacity/growth/sign"

ENV_NAMES = ("COOKIE_QUARK", "QUARK_INFO_URL")

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_6_2 like Mac OS X; zh-cn) "
      "AppleWebKit/601.1.46 (KHTML, like Gecko) Mobile/22G100 "
      "Quark/10.17.1.1085 QKCloud/10.17.1.1085 Mobile")

# 今天已签到
CODE_ALREADY_SIGNED = 44210
# 登录态失效（凭证过期 / 退出登录 / 改密）
CODE_NEED_LOGIN = 31001


class ConfigError(Exception):
    """账号配置缺失或格式不对"""


class QuarkError(Exception):
    """接口返回错误"""


def human_size(value):
    """字节数转可读容量"""
    try:
        size = float(value)
    except (TypeError, ValueError):
        return "-"
    units = ("B", "KB", "MB", "GB", "TB")
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024.0
        index += 1
    if index == 0:
        return "%d B" % size
    return "%.2f %s" % (size, units[index])


# --------------------------------------------------------------------------
# 账号解析
# --------------------------------------------------------------------------

def split_account_entries(raw_value):
    """
    把 COOKIE_QUARK 拆成多个账号条目。
    支持换行、&& 或 $ 分隔（兼容从笔记、CI Secrets 里粘贴过来的各种格式）。
    """
    if not raw_value or not raw_value.strip():
        raise ConfigError("未配置 COOKIE_QUARK，或变量内容为空")
    entries = [e.strip() for e in re.split(r"\r?\n|&&|\$", raw_value)]
    entries = [e for e in entries if e]
    if not entries:
        raise ConfigError("COOKIE_QUARK 中没有可用的账号配置")
    return entries


def extract_params(url):
    """
    从抓包 URL 里取出 kps / sign / vcode。

    注意：夸克凭证本身可能含字面量 "+"，而 parse_qs() 会按表单语义把 "+"
    当成空格，导致凭证被改坏。这里自己切 query，只做 percent-decode，
    保留真实的加号。
    """
    params = {}
    for part in urllib.parse.urlparse(url).query.split("&"):
        if not part:
            continue
        key, separator, value = part.partition("=")
        key = urllib.parse.unquote(key)
        if key in params:
            continue
        params[key] = urllib.parse.unquote(value) if separator else ""
    return {name: params.get(name, "") for name in ("kps", "sign", "vcode")}


def parse_info_url(entry):
    """校验并拆解一个账号条目，返回 dict：info_url / kps / sign / vcode"""
    entry = (entry or "").strip()
    if not entry:
        raise ConfigError("账号配置为空")

    # 兼容 "url=https://..." 这种带字段名的写法
    if entry.lower().startswith("url="):
        entry = entry[4:].strip()

    if not entry.lower().startswith("http"):
        raise ConfigError(
            "账号配置需要是 growth/info 的完整 URL（以 https://drive-m.quark.cn/ 开头），"
            "当前内容不是 URL：%s" % entry[:60]
        )
    if not urllib.parse.urlparse(entry).query:
        raise ConfigError("URL 里没有查询参数，请确认复制的是含 ? 后面部分的完整 URL")

    creds = extract_params(entry)
    missing = [k for k, v in creds.items() if not v]
    if missing:
        raise ConfigError(
            "URL 缺少参数 %s，请确认复制的是 /1/clouddrive/capacity/growth/info 的完整 URL"
            % ",".join(missing)
        )
    account = {"info_url": entry}
    account.update(creds)
    return account


def sign_url_from(info_url):
    """
    签到接口与查询接口共用同一套查询参数，只把 path 换成 growth/sign。
    参数必须整段沿用，否则会被判成游客（401 / 31001）。
    """
    query = urllib.parse.urlparse(info_url).query
    return INFO_HOST + SIGN_PATH + ("?" + query if query else "")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def build_opener(proxy=None):
    """
    构造 opener。
    默认强制直连（ProxyHandler({})）：避免本机开着 Charles / 抓包工具时
    请求被中间人劫持，导致 SSL 证书校验失败。
    """
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        handler = urllib.request.ProxyHandler({})
    context = ssl.create_default_context()
    return urllib.request.build_opener(
        handler, urllib.request.HTTPSHandler(context=context))


def _decode(raw, headers):
    if headers.get("content-encoding") == "gzip":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass
    text = raw.decode("utf-8", "replace")
    try:
        return json.loads(text)
    except ValueError:
        raise QuarkError("响应不是合法 JSON：%s" % text[:200])


def request_json(opener, url, method="GET", body=None, timeout=15, retries=3):
    """发请求并解析 JSON，网络类错误退避重试。返回 (status, dict)。"""
    headers = {
        "user-agent": UA,
        "accept": "*/*",
        "accept-encoding": "gzip",
        "origin": "https://b.quark.cn",
        "referer": "https://b.quark.cn/",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["content-type"] = "application/json;"

    last_error = None
    for attempt in range(1, retries + 1):
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with opener.open(request, timeout=timeout) as response:
                return response.status, _decode(response.read(), response.headers)
        except urllib.error.HTTPError as error:
            # 4xx / 5xx 时服务端仍会返回 JSON 错误体，交给业务层判断
            return error.code, _decode(error.read(), error.headers)
        except (urllib.error.URLError, ssl.SSLError, OSError) as error:
            last_error = error
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise QuarkError("网络请求失败：%s" % last_error)


def fetch_info(opener, info_url, timeout=15, retries=3):
    """查询签到状态。URL 原样使用，不做任何改写。"""
    status, payload = request_json(opener, info_url, "GET", None, timeout, retries)
    code = payload.get("code")
    if code == CODE_NEED_LOGIN or status == 401:
        raise QuarkError(
            "登录态失效（code=%s）：请重新抓包 growth/info 的完整 URL 并更新配置" % code)
    if code != 0:
        raise QuarkError("查询失败：HTTP %s code=%s message=%s"
                         % (status, code, payload.get("message")))
    return payload.get("data") or {}


def do_sign(opener, info_url, cyclic=True, timeout=15, retries=3):
    """
    执行签到。返回 (signed_now, message, reward_bytes)。
    signed_now=False 表示今天已经签过，不算失败。
    """
    status, payload = request_json(
        opener, sign_url_from(info_url), "POST", {"sign_cyclic": bool(cyclic)},
        timeout, retries)
    code = payload.get("code")
    if code == 0:
        data = payload.get("data") or {}
        return True, "签到成功", data.get("sign_daily_reward")
    if code == CODE_ALREADY_SIGNED:
        return False, "今天已经签过到了", None
    if code == CODE_NEED_LOGIN or status == 401:
        raise QuarkError("登录态失效（code=%s）：请重新抓包并更新配置" % code)
    raise QuarkError("签到失败：HTTP %s code=%s message=%s"
                     % (status, code, payload.get("message")))


# --------------------------------------------------------------------------
# 结果展示
# --------------------------------------------------------------------------

def summarize(data):
    """把接口返回整理成统一结构"""
    cap_sign = data.get("cap_sign") or {}
    cap_growth = data.get("cap_growth") or {}
    records = cap_sign.get("sign_records") or []

    last_reward = None
    last_reward_time = None
    if records:
        record = records[0]
        last_reward = record.get("reward_cap")
        if record.get("sign_time"):
            last_reward_time = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(record["sign_time"] / 1000.0))

    return {
        "signed_today": bool(cap_sign.get("sign_daily")),
        "sign_progress": cap_sign.get("sign_progress"),
        "sign_target": cap_sign.get("sign_target"),
        "today_reward": human_size(cap_sign.get("sign_daily_reward")),
        "last_reward": human_size(last_reward) if last_reward else None,
        "last_reward_time": last_reward_time,
        "total_cap": human_size(cap_growth.get("cur_total_cap")),
        "total_sign_days": cap_growth.get("cur_total_sign_day"),
        "used_cap": human_size(data.get("use_capacity")),
        "member_type": data.get("member_type"),
    }


def print_result(result, as_json):
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    before = result.get("before") or {}
    print("=" * 56)
    print("账号：%s" % result.get("name", ""))
    if before:
        print("  会员类型   ：%s" % (before.get("member_type") or "-"))
        print("  当前总容量 ：%s" % before.get("total_cap"))
        print("  已用空间   ：%s" % before.get("used_cap"))
        print("  连签进度   ：%s / %s 天（累计 %s 天）" % (
            before.get("sign_progress"), before.get("sign_target"),
            before.get("total_sign_days")))
        print("  今日奖励   ：%s" % before.get("today_reward"))
        if before.get("last_reward_time"):
            print("  上次签到   ：%s（%s）" % (
                before.get("last_reward_time"), before.get("last_reward")))
    print("  执行结果   ：%s %s" % (
        "✅" if result.get("ok") else "❌", result.get("message")))
    if result.get("reward"):
        print("  本次获得   ：%s" % result["reward"])
    after = result.get("after") or {}
    if after and after.get("total_cap") != before.get("total_cap"):
        print("  签到后容量 ：%s" % after.get("total_cap"))


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def run_account(opener, name, entry, args):
    """单账号流程，返回结果 dict"""
    result = {"name": name, "ok": False, "stage": "init", "message": ""}
    try:
        info_url = parse_info_url(entry)["info_url"]

        before = summarize(fetch_info(opener, info_url, args.timeout, args.retries))
        result["before"] = before

        if before["signed_today"]:
            result.update({"ok": True, "stage": "already",
                           "message": "今天已签到，无需重复签到"})
        elif args.check:
            result.update({"ok": True, "stage": "check",
                           "message": "今天还没签到（--check 模式，不执行签到）"})
        else:
            signed_now, message, reward = do_sign(
                opener, info_url, args.cyclic, args.timeout, args.retries)
            result.update({
                "ok": True,
                "stage": "sign" if signed_now else "already",
                "message": message,
                "reward": human_size(reward) if reward else None,
            })
            try:
                result["after"] = summarize(
                    fetch_info(opener, info_url, args.timeout, args.retries))
            except QuarkError:
                pass
    except ConfigError as error:
        result.update({"ok": False, "stage": "config", "message": str(error)})
    except QuarkError as error:
        result.update({"ok": False, "stage": "error", "message": str(error)})
    except Exception as error:  # 兜底：单账号异常不影响其他账号
        result.update({"ok": False, "stage": "error",
                       "message": "%s: %s" % (type(error).__name__, error)})
    return result


def load_entries(cli_url):
    """取账号列表：--url 优先，其次环境变量 COOKIE_QUARK / QUARK_INFO_URL"""
    if cli_url:
        return split_account_entries(cli_url)
    for env_name in ENV_NAMES:
        raw = os.environ.get(env_name)
        if raw and raw.strip():
            return split_account_entries(raw)
    raise ConfigError(
        "没有找到账号配置。\n"
        "请设置环境变量 COOKIE_QUARK（粘贴 growth/info 的完整 URL），\n"
        "或使用：python3 checkIn_Quark.py --url \"https://drive-m.quark.cn/...\""
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="夸克网盘自动签到（粘贴一个 URL 即可）")
    parser.add_argument("--url", "-u", help="growth/info 完整 URL，多个用 $ 或换行分隔")
    parser.add_argument("--check", action="store_true", help="只查询状态，不签到")
    parser.add_argument("--cyclic", dest="cyclic", action="store_true", default=True,
                        help="连签模式（默认开启）")
    parser.add_argument("--no-cyclic", dest="cyclic", action="store_false",
                        help="关闭连签模式")
    parser.add_argument("--proxy", default=None,
                        help="指定代理，如 http://127.0.0.1:7890；默认直连")
    parser.add_argument("--timeout", type=int, default=15, help="单次请求超时秒数，默认 15")
    parser.add_argument("--retries", type=int, default=3, help="网络失败重试次数，默认 3")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args(argv)

    try:
        entries = load_entries(args.url)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2

    opener = build_opener(args.proxy)
    results = []
    for index, entry in enumerate(entries, 1):
        result = run_account(opener, "账号%d" % index, entry, args)
        results.append(result)
        print_result(result, args.json)

    if not args.json and len(results) > 1:
        succeeded = sum(1 for item in results if item.get("ok"))
        print("=" * 56)
        print("汇总：成功 %d / 共 %d" % (succeeded, len(results)))

    return 0 if all(item.get("ok") for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())