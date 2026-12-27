#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Botkeep Immediate Free 服务器自动续期检查。

仿 service-maintenance(OBSDNHOST 自动续期)的结构:
登录后逐台打开服务器概览页读取到期时间:
- 续期窗口未开启(页面没有 Renew 按钮)时打印阶段结论并退出 0,
  这只说明本轮无需续期,不等于续期成功。
- 有 Renew 按钮时点击续期;确认环节先检查页面金额,
  出现大于 0 的金额立刻停下报错,绝不付款。
- 续期后重新读取到期时间,与点击前比较,顺延了才报成功。

凭据只从环境变量读取:BOTKEEP_EMAIL / BOTKEEP_PASSWORD 必填,
TG_BOT_TOKEN / TG_CHAT_ID 可选(Telegram 通知),
BOTKEEP_SERVER_URL 可选(指定某台服务器概览页地址;
不填则自动从控制台发现全部服务器)。
日志与通知只显示打码邮箱,绝不打印密码。
"""

import os
import re
import sys
import time
from datetime import datetime

EMAIL = os.environ.get("BOTKEEP_EMAIL") or ""
PASSWORD = os.environ.get("BOTKEEP_PASSWORD") or ""
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN") or ""
TG_CHAT_ID = os.environ.get("TG_CHAT_ID") or ""
SERVER_URL = os.environ.get("BOTKEEP_SERVER_URL") or ""

BASE_URL = "https://botkeep.cloud"


def masked_email() -> str:
    if "@" in EMAIL:
        name, domain = EMAIL.split("@", 1)
        if len(name) > 4:
            return f"{name[:2]}****{name[-2:]}@{domain}"
        return f"{name[:1]}****@{domain}"
    return "****"


def send_telegram_message(message: str):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("ℹ️ Telegram 未配置,跳过通知")
        return
    try:
        import requests

        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
        resp = requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message}, timeout=10)
        if resp.ok:
            with open("/tmp/tg_notified", "w") as f:
                f.write("1")
            print("✅ Telegram 通知已发送")
        else:
            print(f"⚠️ Telegram 发送失败: HTTP {resp.status_code}")
    except Exception as e:
        print(f"⚠️ Telegram 发送失败: {type(e).__name__}")


def format_notification(status: str, extra: str = "", expiry: str = "") -> str:
    local_time = time.gmtime(time.time() + 8 * 3600)
    now = time.strftime("%Y-%m-%d %H:%M:%S", local_time)
    lines = [
        "🖥️ Botkeep 续期通知",
        "",
        status,
        f"👤 登录账户: {masked_email()}",
    ]
    if expiry:
        lines.append(f"📅 到期时间: {expiry}")
    if extra:
        lines.append(extra)
    lines.append(f"⏱️ 检查时间: {now} (新加坡)")
    return "\n".join(lines)


def fail(status: str, detail: str = "", expiry: str = ""):
    print(f"❌ {status}" + (f": {detail}" if detail else ""))
    send_telegram_message(format_notification(f"❌ {status}", extra=detail, expiry=expiry))
    sys.exit(1)


# ---------- 基础工具 ----------
def js(sb, script, default=None):
    try:
        result = sb.execute_script(script)
        return default if result is None else result
    except Exception:
        try:
            result = sb.cdp.evaluate("(function(){ " + script + " })()")
            return default if result is None else result
        except Exception:
            return default


def page_text(sb) -> str:
    return js(sb, "return document.body ? document.body.innerText : ''", "") or ""


# 找可见可点的按钮并点击第一个文字匹配的;返回被点按钮文字,没找到返回空串
CLICK_BUTTON_JS = """
var pattern = new RegExp(arguments[0], 'i');
var els = document.querySelectorAll('button, a, [role="button"]');
for (var i = 0; i < els.length; i++) {
    var t = (els[i].innerText || '').trim();
    if (!t || !pattern.test(t)) continue;
    var r = els[i].getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (els[i].disabled || els[i].getAttribute('aria-disabled') === 'true') continue;
    els[i].scrollIntoView({block: 'center'});
    els[i].click();
    return t;
}
return '';
"""

FIND_BUTTON_JS = """
var pattern = new RegExp(arguments[0], 'i');
var els = document.querySelectorAll('button, a, [role="button"]');
for (var i = 0; i < els.length; i++) {
    var t = (els[i].innerText || '').trim();
    if (!t || !pattern.test(t)) continue;
    var r = els[i].getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (els[i].disabled || els[i].getAttribute('aria-disabled') === 'true') continue;
    return t;
}
return '';
"""


def click_button_matching(sb, pattern: str) -> str:
    return js(sb, CLICK_BUTTON_JS.replace("arguments[0]", repr(pattern)), "") or ""


def find_button_matching(sb, pattern: str) -> str:
    return js(sb, FIND_BUTTON_JS.replace("arguments[0]", repr(pattern)), "") or ""


# ---------- 页面解析 ----------
# 例:Expires on 31/12/2026, 21:41 (Europe/Rome)
#     Renewal opens on 30/12/2026, 21:41 (Europe/Rome)
def parse_page_times(text: str):
    expiry = ""
    opens = ""
    m = re.search(r"Expires on\s+([0-9]{1,2}/[0-9]{1,2}/[0-9]{4},?\s*[0-9]{1,2}:[0-9]{2})", text)
    if m:
        expiry = m.group(1)
    m = re.search(r"Renewal opens on\s+([0-9]{1,2}/[0-9]{1,2}/[0-9]{4},?\s*[0-9]{1,2}:[0-9]{2})", text)
    if m:
        opens = m.group(1)
    return expiry, opens


def parse_datetime(raw: str):
    if not raw:
        return None
    raw = raw.replace(",", "").strip()
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def find_positive_amount(text: str) -> str:
    # 只认 total/due/pay/invoice 附近的金额,页面别处的套餐广告价不算
    for line in text.splitlines():
        if re.search(r"total|due|pay|invoice|amount", line, re.I):
            m = re.search(r"[€$£]\s*([0-9]+(?:[.,][0-9]{1,2})?)", line)
            if m and float(m.group(1).replace(",", ".")) > 0:
                return line.strip()[:80]
    return ""


def discover_servers(sb):
    """从控制台收集全部服务器概览页链接;指定了 SERVER_URL 就只用它。"""
    if SERVER_URL:
        return [SERVER_URL]
    sb.open(BASE_URL + "/app")
    sb.wait_for_ready_state_complete()
    sb.sleep(4)
    hrefs = js(sb, """
var out = [];
var els = document.querySelectorAll('a[href*="/app/bots/"]');
for (var i = 0; i < els.length; i++) {
    var h = els[i].href || '';
    var m = h.match(/\\/app\\/bots\\/[^\\/?#]+/);
    if (m) {
        var u = h.split('/app/bots/')[0] + m[0] + '/overview';
        if (out.indexOf(u) === -1) out.push(u);
    }
}
return out;
""", []) or []
    return hrefs


def check_one_server(sb, url: str) -> str:
    """返回: renewed / not_open / no_expiry(非续期型服务器跳过)"""
    print(f"🌐 打开服务器页 {url}")
    sb.open(url)
    sb.wait_for_ready_state_complete()
    sb.sleep(4)
    text = page_text(sb)
    expiry_raw, opens_raw = parse_page_times(text)
    if not expiry_raw:
        print("ℹ️ 页面没有到期时间,不是 Immediate Free 续期型服务器,跳过。")
        return "no_expiry"
    print(f"📅 到期时间原文: Expires on {expiry_raw} (Europe/Rome)")
    if opens_raw:
        print(f"🕐 续期开启原文: Renewal opens on {opens_raw} (Europe/Rome)")

    renew_text = find_button_matching(sb, r"^renew( now)?$") or find_button_matching(sb, r"renew")
    if renew_text and re.search(r"renew\s+in|cooldown", renew_text, re.I):
        print(f"⏳ 续期冷却中(按钮文字: '{renew_text}'),本轮不点击。")
        return "not_open"
    if not renew_text:
        print("⏳ 续期窗口未开启:页面上没有 Renew 按钮,本轮无需续期。")
        return "not_open"

    print(f"✅ 续期按钮可用: '{renew_text}',开始续期...")
    expiry_before = parse_datetime(expiry_raw)
    clicked = click_button_matching(sb, r"^renew( now)?$") or click_button_matching(sb, r"renew")
    if not clicked:
        fail("续期失败", "续期按钮点击失败", expiry=expiry_raw)
    print(f"🖱️ 已点击续期按钮: {clicked}")
    sb.sleep(5)
    sb.wait_for_ready_state_complete()

    # 处理确认弹窗:逐个点 Confirm/Renew/Continue 类按钮;
    # 点之前先查应付金额,大于 0 立刻停下,绝不付款
    confirm_pattern = r"confirm|renew|continue|proceed"
    for step in range(1, 7):
        text = page_text(sb)
        amount = find_positive_amount(text)
        if amount:
            fail("续期已停下", f"页面出现大于 0 的金额({amount}),未付款,请手动确认",
                 expiry=expiry_raw)
        confirm_text = find_button_matching(sb, confirm_pattern)
        if not confirm_text:
            print(f"ℹ️ 第 {step} 步:没有更多确认按钮,进入结果核对")
            break
        # 弹窗里的按钮通常就是确认;和页面原 Renew 按钮同名时也点,
        # 但核对阶段会以到期时间是否顺延为准,不会误报成功
        clicked = click_button_matching(sb, confirm_pattern)
        print(f"🖱️ 第 {step} 步点击确认按钮: {clicked}")
        sb.sleep(5)
        sb.wait_for_ready_state_complete()

    # 核对到期时间是否顺延
    sb.open(url)
    sb.wait_for_ready_state_complete()
    sb.sleep(4)
    new_expiry_raw, _ = parse_page_times(page_text(sb))
    if new_expiry_raw:
        print(f"📅 续期后到期时间原文: Expires on {new_expiry_raw} (Europe/Rome)")
    expiry_after = parse_datetime(new_expiry_raw)
    extended = False
    if expiry_before and expiry_after:
        extended = expiry_after > expiry_before
    elif new_expiry_raw and expiry_raw:
        extended = new_expiry_raw != expiry_raw

    if extended:
        print(f"✅ 续期成功,到期时间已顺延: {expiry_raw} -> {new_expiry_raw}")
        send_telegram_message(format_notification("✅ 续期成功", expiry=new_expiry_raw))
        return "renewed"
    fail("续期未成功", "点击续期后到期时间未顺延,请登录后台检查",
         expiry=new_expiry_raw or expiry_raw)
    return "failed"


def main():
    print("#" * 25)
    print("   Botkeep 自动续期检查")
    print("#" * 25)

    if not EMAIL or not PASSWORD:
        missing = []
        if not EMAIL:
            missing.append("BOTKEEP_EMAIL")
        if not PASSWORD:
            missing.append("BOTKEEP_PASSWORD")
        print(f"❌ 缺少必填环境变量: {', '.join(missing)},脚本终止。")
        sys.exit(1)

    print(f"👤 登录账户: {masked_email()}")

    from seleniumbase import SB

    headless = os.environ.get("HEADLESS", "false").lower() == "true"
    with SB(uc=True, headless=headless, locale_code="en-US") as sb:
        try:
            sb.set_window_size(1920, 1080)
        except Exception:
            pass

        # ---- 登录(单轮只试 1 次) ----
        print(f"🌐 打开登录页 {BASE_URL}/login")
        try:
            sb.open(BASE_URL + "/login")
            sb.wait_for_ready_state_complete()
            sb.sleep(3)
            # 隐私/存储提示:只选必要存储
            click_button_matching(sb, r"continue with necessary only")
            sb.sleep(1)
            print("📧 填写邮箱...")
            sb.input('input[type="email"], input[name="email"]', EMAIL)
            sb.sleep(1)
            print("🔑 填写密码...")
            sb.input('input[type="password"]', PASSWORD)
            sb.sleep(1)
        except Exception as e:
            fail("登录失败", f"打开登录页或填写表单异常: {type(e).__name__}")

        try:
            clicked = click_button_matching(sb, r"^sign\s*in$|log\s*in")
            if not clicked:
                sb.click('button[type="submit"]')
                clicked = "submit"
            print(f"🖱️ 提交登录: {clicked}")
            sb.sleep(6)
            sb.wait_for_ready_state_complete()
        except Exception as e:
            fail("登录失败", f"提交登录异常: {type(e).__name__}")

        if "/login" in sb.get_current_url():
            fail("登录失败", "登录后仍在登录页,可能密码错误或被验证拦下")
        print("✅ 登录成功")

        servers = discover_servers(sb)
        if not servers:
            fail("未找到服务器", "控制台里没有发现服务器链接,请检查账号或设置 BOTKEEP_SERVER_URL")
        print(f"🖥️ 共发现 {len(servers)} 台服务器")

        results = [check_one_server(sb, url) for url in servers]
        if "renewed" in results:
            print("🏁 本轮已完成续期")
        elif all(r in ("not_open", "no_expiry") for r in results):
            print("🏁 续期窗口未开启,本轮无需续期(不等于续期成功)")
        print("🏁 脚本执行完毕")


if __name__ == "__main__":
    main()
