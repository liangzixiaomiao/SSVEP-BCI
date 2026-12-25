# SSVEP 四类输出 → 小车动作

## 1. 类别映射

SSVEP 解码器输出四类概率（类别索引由训练时的标签顺序决定，默认按下面顺序）：

| 类别索引 | 标签 | 动作 `action` | 差速底盘等效运动 |
|---|---|---|---|
| 0 | `forward` | `forward` | 直线前进 |
| 1 | `left` | `left` | 弧线左转（`linear>0, angular>0`） |
| 2 | `right` | `right` | 弧线右转（`linear>0, angular<0`） |
| 3 | `stop` | `stop` | 立即停止（最高优先级、幂等） |

若训练标签顺序不同，构造 `ActionMapper(class_map={0:"stop",1:"forward",...})` 覆盖即可，**不要**改固件。

“原地左/右转”只需把设备配置 `turn_in_place` 置为 `true`（`POST /api/v1/config` → `{"patch":{"turn_in_place":true}}`），
无需改主机代码。

## 2. 为什么不能"直接透传预测结果"

单帧 SSVEP 输出抖动明显，直接透传会出现「抽动」（每帧一个动作）。映射层必须提供：

1. **置信度阈值**：`prob < threshold`（默认 0.55）不动作；
2. **连续帧确认**：同一类连续 `confirm_frames`（默认 2 帧）才执行，抑制眨眼/肌电伪迹；
3. **低置信度停车**：连续 `low_conf_ms`（默认 350 ms）没有可信输出 → 发 `stop`；
4. **保活刷新**：`action` 在设备侧有 `duration_ms` 上限（默认 400 ms）且受 TTL 约束，
   所以同一动作要按 `refresh_ms`（默认 150 ms）重发，否则设备到期自动停车；
5. **异常兜底**：任何发送异常立刻 `stop_safe()`，不让车"带着最后一条指令继续跑"。

## 3. 推荐接入方式（两行代码）

`ssvep.control.carapi.ssvep_mapping.SSVEPCarDriver` 已把上述规则实现好：

```python
from ssvep.control.carapi import make_client
from ssvep.control.carapi.ssvep_mapping import ActionMapper, SSVEPCarDriver

client = make_client("http", base_url="http://192.168.4.1", token="change-me-please")
driver = SSVEPCarDriver(client, ActionMapper(threshold=0.55, confirm_frames=2), refresh_ms=150)

# 实时循环里（约 10~20 Hz 出一次预测）：
while running:
    probs = decoder.step(eeg_window)        # 你的解码器，返回 4 类概率
    idx = int(max(range(len(probs)), key=lambda i: probs[i]))
    driver.step(idx, float(probs[idx]), now_ms=int(t_ms))
# 退出时：
driver.emergency_stop()
```

等价的手写版本（不使用 `SSVEPCarDriver`）：

```python
if conf >= 0.55 and idx == last_idx and stable_frames >= 2:
    client.action(ACTION_MAP[idx], duration_ms=400)   # 每 150ms 刷新一次
elif low_conf_long_enough:
    client.stop("low_confidence")
```

## 4. 与实时链路的时序约束

| 环节 | 预算（目标值，未在真机验证） | 依据 |
|---|---|---|
| 滑窗推理周期 | 100~200 ms | SSVEP 常用 1s 窗、步进 100~200ms |
| 主机→设备单程 | 局域网 5~30 ms（AP 直连更低） | 与路由器/信道有关 |
| 设备 TTL 下限 | ≥ 3 × 主循环周期 | 一次丢包不至于停车 |
| 看门狗 | ≥ 2 × 刷新周期 | 默认 800ms，配 150ms 刷新有 5 次余量 |

因此 `ttl_ms` 建议 300 ms、`refresh_ms` 150 ms、`watchdog_ms` 800 ms。
**这三项都是配置项，可现场调，但不要为了"跟手"把 ttl 压到 100ms 以下**——网络抖动会频繁触发自动停车。

## 5. 安全红线（来自团队约定）

1. 预测置信度不足 → `stop`，绝不"沿用上一类"继续跑；
2. 任何网络/协议异常 → `stop_safe()`，并记录原因；
3. `stop` 不参与 seq 单调检查，随时可发；重复发不会出错；
4. 主机侧不使用"无限时长"的运动指令：`drive` 必须带 `ttl_ms`，`action` 必须带 `duration_ms`；
5. 真实硬件下发必须经项目经理报备用户确认，默认只走 Mock/本地假服务器。

## 6. 训练标签与类别顺序的核对方法

```python
from ssvep.control.carapi.ssvep_mapping import actions_from_labels
labels = actions_from_labels(["forward", "left", "right", "stop"])  # 与训练配置对照
```

如果标签顺序来自 `configs/*.yaml`，把该文件里的 `labels` 直接传入上面的函数即可校验，
避免"模型第 1 类其实是 right"这种静默映射错误。
