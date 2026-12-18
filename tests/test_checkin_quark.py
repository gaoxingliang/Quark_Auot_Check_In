import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

import checkIn_Quark
from checkIn_Quark import (
    ConfigError,
    build_targets,
    extract_params,
    human_size,
    main,
    normalize_cookie,
    parse_account_entry,
    parse_info_url,
    sign_url_from,
    split_account_entries,
    summarize,
)

BASE = "https://drive-m.quark.cn/1/clouddrive/capacity/growth/info"
QUERY = ("__t=1797488210468&sign_cyclic=true&kps=KPS%2Bvalue%3D%3D"
         "&sign=SIGN%2Bvalue&vcode=1797488210456&ut=UT&uc_param_str=dnfr")


class SplitEntriesTests(unittest.TestCase):
    def test_newline_and_ampersand_and_dollar(self):
        raw = "url-a\nurl-b&&url-c$url-d"
        self.assertEqual(
            split_account_entries(raw), ["url-a", "url-b", "url-c", "url-d"])

    def test_empty_raises(self):
        for value in (None, "", "   \n  "):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError):
                    split_account_entries(value)


class ExtractParamsTests(unittest.TestCase):
    def test_keeps_literal_plus_signs(self):
        # 夸克凭证里的 "+" 不能被当成空格
        creds = extract_params(BASE + "?kps=a+b&sign=c+d&vcode=e+f")
        self.assertEqual(creds["kps"], "a+b")
        self.assertEqual(creds["sign"], "c+d")
        self.assertEqual(creds["vcode"], "e+f")

    def test_percent_encoded_values_are_decoded(self):
        creds = extract_params(BASE + "?" + QUERY)
        self.assertEqual(creds["kps"], "KPS+value==")
        self.assertEqual(creds["sign"], "SIGN+value")
        self.assertEqual(creds["vcode"], "1797488210456")

    def test_missing_params_returns_empty(self):
        creds = extract_params(BASE + "?kps=only")
        self.assertEqual(creds["sign"], "")
        self.assertEqual(creds["vcode"], "")


class ParseInfoUrlTests(unittest.TestCase):
    def test_valid_url(self):
        account = parse_info_url(BASE + "?" + QUERY)
        self.assertEqual(account["info_url"], BASE + "?" + QUERY)
        self.assertEqual(account["vcode"], "1797488210456")

    def test_url_equals_prefix_is_stripped(self):
        account = parse_info_url("url=" + BASE + "?" + QUERY)
        self.assertTrue(account["info_url"].startswith(BASE))

    def test_non_url_rejected(self):
        with self.assertRaises(ConfigError):
            parse_info_url("kps=a;sign=b;vcode=c")

    def test_url_without_query_rejected(self):
        with self.assertRaises(ConfigError):
            parse_info_url(BASE)

    def test_url_missing_credentials_rejected(self):
        with self.assertRaises(ConfigError) as ctx:
            parse_info_url(BASE + "?kps=a&sign=b")
        self.assertIn("vcode", str(ctx.exception))


class SignUrlTests(unittest.TestCase):
    def test_only_path_changes(self):
        info_url = BASE + "?" + QUERY
        sign_url = sign_url_from(info_url)
        self.assertTrue(sign_url.startswith(
            "https://drive-m.quark.cn/1/clouddrive/capacity/growth/sign?"))
        # 参数必须整段保留，一个都不能丢
        self.assertEqual(sign_url.split("?", 1)[1], QUERY)


class HumanSizeTests(unittest.TestCase):
    def test_units(self):
        self.assertEqual(human_size(0), "0 B")
        self.assertEqual(human_size(1024), "1.00 KB")
        self.assertEqual(human_size(20971520), "20.00 MB")
        self.assertEqual(human_size("bad"), "-")


class SummarizeTests(unittest.TestCase):
    def test_fields(self):
        data = {
            "member_type": "NORMAL",
            "use_capacity": 1024 ** 3,
            "cap_growth": {"cur_total_cap": 2 * 1024 ** 3, "cur_total_sign_day": 213},
            "cap_sign": {
                "sign_daily": True,
                "sign_progress": 3,
                "sign_target": 7,
                "sign_daily_reward": 20971520,
                "sign_records": [{"reward_cap": 20971520, "sign_time": 1797488212000}],
            },
        }
        info = summarize(data)
        self.assertTrue(info["signed_today"])
        self.assertEqual(info["today_reward"], "20.00 MB")
        self.assertEqual(info["total_cap"], "2.00 GB")
        self.assertEqual(info["total_sign_days"], 213)
        self.assertEqual(info["sign_progress"], 3)
        self.assertTrue(info["last_reward_time"])


class CookieModeTests(unittest.TestCase):
    def test_normalize_strips_prefix_and_noise(self):
        raw = " Cookie: __puus=abc; quark_session=def; \n"
        self.assertEqual(normalize_cookie(raw), "__puus=abc; quark_session=def")

    def test_normalize_rejects_empty(self):
        with self.assertRaises(ConfigError):
            normalize_cookie("   ")

    def test_normalize_rejects_cookie_without_token(self):
        with self.assertRaises(ConfigError) as ctx:
            normalize_cookie("foo=bar; baz=1")
        self.assertIn("__puus", str(ctx.exception))

    def test_normalize_rejects_truncated_with_ellipsis(self):
        for bad in ("__puus=abc\u2026def", "__puus=abc...def"):
            with self.assertRaises(ConfigError) as ctx:
                normalize_cookie(bad)
            self.assertIn("截断", str(ctx.exception))

    def test_normalize_strips_zero_width_chars(self):
        self.assertEqual(normalize_cookie("__puus=abc\u200b; quark_session=d"), "__puus=abc; quark_session=d")

    def test_entry_detects_url_mode(self):
        account = parse_account_entry(BASE + "?" + QUERY)
        self.assertEqual(account["type"], "url")

    def test_entry_detects_cookie_mode(self):
        account = parse_account_entry("__puus=abc; quark_session=def")
        self.assertEqual(account["type"], "cookie")
        self.assertEqual(account["cookie"], "__puus=abc; quark_session=def")

    def test_entry_accepts_cookie_prefix(self):
        account = parse_account_entry("cookie=__pus=abc")
        self.assertEqual(account["type"], "cookie")
        self.assertEqual(account["cookie"], "__pus=abc")

    def test_entry_rejects_garbage(self):
        with self.assertRaises(ConfigError):
            parse_account_entry("这不是凭证")

    def test_cookie_targets_use_pc_host(self):
        account = parse_account_entry("__puus=abc; quark_session=def")
        info_url, sign_url, headers = build_targets(account)
        self.assertTrue(info_url.startswith(
            "https://drive-pc.quark.cn/1/clouddrive/capacity/growth/info?"))
        self.assertTrue(sign_url.startswith(
            "https://drive-pc.quark.cn/1/clouddrive/capacity/growth/sign?"))
        self.assertIn("pr=ucpro&fr=pc", info_url)
        self.assertEqual(headers["cookie"], "__puus=abc; quark_session=def")

    def test_url_targets_carry_no_cookie(self):
        account = parse_account_entry(BASE + "?" + QUERY)
        _, sign_url, headers = build_targets(account)
        self.assertTrue(sign_url.startswith(
            "https://drive-m.quark.cn/1/clouddrive/capacity/growth/sign?"))
        self.assertEqual(headers, {})

    def test_main_with_bad_cookie_returns_1(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--cookie", "foo=bar"])
        self.assertEqual(code, 1)
        self.assertIn("__puus", out.getvalue())


class MainTests(unittest.TestCase):
    def test_missing_config_returns_2(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([])
        self.assertEqual(code, 2)
        self.assertIn("COOKIE_QUARK", err.getvalue())

    def test_url_without_query_returns_1(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--url", "https://example.com/not-quark"])
        self.assertEqual(code, 1)
        self.assertIn("没有查询参数", out.getvalue())

    def test_url_missing_credentials_returns_1(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--url", "https://drive-m.quark.cn/1/clouddrive/"
                                 "capacity/growth/info?kps=only"])
        self.assertEqual(code, 1)
        self.assertIn("缺少参数", out.getvalue())


if __name__ == "__main__":
    unittest.main()