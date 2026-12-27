# Botkeep Immediate Free 服务器自动续期

Botkeep 的 Immediate Free 服务器每 4 天到期,续期窗口在到期前 24 小时开启
(页面显示 `Renewal opens on ...`),错过会被回收。
本项目仿 [service-maintenance](https://github.com/FrankinRoosevelt/service-maintenance)
(OBSDNHOST 自动续期)的结构,用 GitHub Actions 定时自动完成登录续期。

## 工作原理

- `.github/workflows/botkeep-check.yml`:每 4 小时(UTC :50)运行一次,也可手动触发。
- `check_botkeep.py`:用 SeleniumBase 打开 Botkeep 登录页登录,
  自动发现账号下全部服务器,逐台打开概览页读取到期时间;
  页面出现 Renew 按钮(续期窗口开启)时自动点击续期并处理确认弹窗,
  续期后核对到期时间确实顺延了才报成功。
- 确认环节出现大于 0 的金额会立刻停下报错,绝不付款。
- 结果可推送 Telegram;脚本没发通知就失败时工作流会兜底补发告警。

## 配置

在仓库 Settings → Secrets and variables → Actions 里添加:

| Secret | 必填 | 说明 |
| --- | --- | --- |
| `BOTKEEP_EMAIL` | ✅ | Botkeep 登录邮箱 |
| `BOTKEEP_PASSWORD` | ✅ | Botkeep 登录密码 |
| `BOTKEEP_SERVER_URL` | ❌ | 指定某台服务器概览页地址;不填则自动发现全部服务器 |
| `TG_BOT_TOKEN` | ❌ | Telegram 机器人 token(通知用) |
| `TG_CHAT_ID` | ❌ | Telegram 接收通知的 chat id |

配置好后到 Actions 页手动 Run workflow 试一次:
续期窗口未开启时日志会显示「续期窗口未开启,本轮无需续期」,属正常。

## 注意

- 续期按钮只在窗口开启后才出现在页面上,窗口外脚本只检查不点击。
- 如果 Botkeep 以后给登录加验证码、或拦截 GitHub Actions 的出口 IP,
  需要像 service-maintenance 那样先切家宽出口再登录。
