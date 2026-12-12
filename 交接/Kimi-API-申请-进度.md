# Kimi 开放平台 API key 申请 · 进度（2026-11-20 01:33）

## 现状：卡在滑块验证，等她本人拖
```
页面 platform.kimi.com/login（已开在她的 Edge，profile=edgeprof, CDP 9222）
手机号 17361686467 已填、协议已勾
点“发送验证码” → 弹「请完成安全验证」滑块拼图
我拖了 2 次都没过（截图 _tmp\_cap_after.png / _cap_after2.png，拼图被重置）
→ 按“同一动作两次不成就停手”，交给她拖
```

## 明天继续的步骤（她拖完滑块后）
1. 她拖滑块 → 手机收 6 位码 → 告诉我；
2. 我填码 → 点登录 → 进控制台；
3. 建 API key（命名如 `dsh-kimi`），存 `C:\Users\28579\.dsh\secrets\kimi.json`；
4. 装 `dsh-provider-hub` 0.4.5（0 deps / 0 peer，59 家渠道一键写官方路由），把 key 填进去；
5. 验：`subagent(provider="kimi", model="kimi-k3", prompt="挑错")` 能返回即通。

## 备选（不需要她做任何事）
- 本地千问 3B GGUF：`Qwen/Qwen2.5-3B-Instruct-GGUF` 的 `q4_k_m` 约 2.0GB，离线、不用账号。

## 红线（写给自己）
- 滑块/图形验证码不代做，交她本人；
- 她的账号密码不碰，验证码由她口头给。