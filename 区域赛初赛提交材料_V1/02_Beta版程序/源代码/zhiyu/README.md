# 知域 ZhiYu — 基于 MAR 元认知多智能体推理的跨终端可信信息感知系统

> 第二十届全国大学生软件创新大赛 · 赛题二：**AI 融入日常**  
> 论文基座：*MAR: Metacognitive Agentic Reasoning for Multimodal Fake News Detection* (ACM SIGKDD 2026)

---

## 一、核心创新：从 KDD 顶会算法到「手机 50% + 手表 50% 均势协同」日常产品

传统多模态虚假信息检测局限于学术数据集上的静态单次分类；而在真实日常生活中，信息误导往往发生在**饭局口述、通勤听闻、微信群刷屏冲动转发、缺乏现场前提的模糊通知**等瞬间。知域将 MAR 论文的核心机制升级为 **「跨终端人机协同元认知核验（Cross-Device Human-in-the-Loop MAR）」**，让手机与智能手表各自承担不可替代的 50% 核心价值：

| 终端 | 权重与定位 | 不可替代的日常主场 |
| --- | --- | --- |
| **Android 手机端** | **50% · 深度证据显微镜 & 辩论剧场** | 图文深度采集（支持系统 `ACTION_SEND` 分享、图卡与本地上传）、**原图 vs ELA 压缩误差篡改热力图切换**、MAR 三轮 Believer vs Skeptic（`Draft → Self-Critique → Refine`）元认知辩论可视化、权威溯源外链与 **V1→V2 版本演进 Diff 对照** |
| **Wear OS 圆屏手表端** | **50% · 全天候防谣护盾 & 1 秒元认知控台** | ① **无手机态独立首核入口**：聚餐/通勤不便掏手机时，抬腕轻点中央声波球或**双甩腕手势（加速度传感器触发）**即刻发起语音核验；<br>② **传感情境感知与零打断哨兵**：融合 `TYPE_ACCELEROMETER` 实时识别静坐/步行通勤状态并动态切换呈现策略，沿圆屏边缘以**自绘弧形光环**同步 MAR 推理进度，遇高危伪造立即触发**分级震动 + 珊瑚红「暂缓转发」护栏**；<br>③ **辩论僵局 1 秒元认知介入（核心亮点）**：当 MAR 的 `Self-Critique` 或 `Routing Agent` 发现上下文缺口时，手表直接推送 **2~3 个大触控圆角芯片**（如 `⚡ 带回家后补拍`、`⚡ 教务网无公告`），**全程免表盘打字**，轻触 1 秒即可将人类现场语境注入 `STM/LTM` 记忆并反转双端结论 |

---

## 二、MAR 论文技术完整封装（`engine/`）

- **领域角色生成（§4.2.1）**：Pseudo-Label Agent 提取 ≤3 个中文日常领域标签，合成多学科核查专家画像 $P_i$。
- **视觉取证与反图桥接（§4.3.2 + 工程创新）**：集成 **RapidOCR 文字提取** + **8×6 分块 ELA（Error Level Analysis）局部压缩误差热力图** + **64 位感知哈希（pHash/dHash）汉明距离反向搜图**，并配备 **SHA-256 内容寻址 LRU 取证缓存**（使 V1→V2 跨端补证反转跳过重复 OCR/ELA 推理，耗时降至毫秒级）。
- **零配置局域网设备发现与传感融合协同**：内置 UDP 广播自动发现应答器（`backend/discovery.py` + `/api/v1/discovery`），手机与手表配对页支持一键自动发现局域网/模拟器服务地址；手表端融合加速度传感器持续感知运动姿态与甩腕动作，自动关联情境元数据（`ambient_context`）。
- **动态路由与双阶段事实验证（§4.2.2 & §4.3.1）**：Routing Agent 计算置信分 $D_r$ 门控决策 `SEARCH` vs `INTERNAL`；检索阶段结合权威验证快照（含 SHA-256 校验）与实时 Wikipedia 公开检索，执行余弦相似度粗排 + LLM 精排打分，严格隔离外部网页不可信指令。
- **三阶段元认知辩论与双记忆（§4.4）**：Believer 正方 vs Skeptic 反方逐轮开展 `Draft → Self-Critique → Refine`，并递归更新短期记忆 `STM` 与长期记忆 `LTM`。
- **三维归因、保守拒判与跨端融合（§4.5 + 团队新增）**：文本/图像/图文一致性三智能体协同输出 4 分类归因；缺少决定性依据或跨端线索自相矛盾时严格保守拒判（`insufficient_evidence`），不编造概率与链接。

---

## 三、快速启动与 DeepSeek API 接入

### 1. 一键启动后端与桌面「双端真机外壳展示台 + MAR 大脑大屏」
- Windows 直接双击 `start-zhiyu.cmd`，或在终端运行：
  ```powershell
  python start_zhiyu.py
  ```
- 浏览器会自动打开 `http://127.0.0.1:18765/`：
  - 左侧为 **高保真旗舰智能手机交互外壳**，中间为 **高保真圆形智能手表交互外壳（含表冠、弧形进度光环与震动反馈动画）**，右侧为 **MAR 实时元认知大脑大屏**。
  - **接入你的 DeepSeek API**：点击网页右上角 **「⚙ 配置 DeepSeek API」**，粘贴你的 `sk-...` DeepSeek API Key，点击「测试连通性 → 保存并启用」，即可让网页展示台、Android 手机 APK 和 Wear OS 手表 APK 全部实时调用 DeepSeek 进行多轮 MAR 辩论！（也可复制 `.env.example` 为 `.env.local` 填写 `DEEPSEEK_API_KEY`）。
  - 未填写 API Key 或赛场断网时，系统自动以透明标注的 **本地混合 MAR 推理引擎（`mar-hybrid-local`）** 运行，保障答辩零翻车。

### 2. 一键同时启动真实 Android 手机 + Wear OS 圆屏手表双模拟器
- Windows 直接双击 `start-zhiyu-emulators.cmd`，或运行：
  ```powershell
  python start_zhiyu.py --with-emulators
  ```
- 脚本将自动启动本地服务、拉起 `Zhiyu_phone`（Android 11）和 `Zhiyu_watch`（Wear OS 13 圆屏 384×384）、安装最新签名 APK（`apk/zhiyu-phone.apk` & `apk/zhiyu-watch.apk`）。
- 两端默认已预填本地配对参数（账号 `demo`、配对码 `202688`、地址 `http://10.0.2.2:18765/api/v1`），轻点「一键绑定」即可与桌面大屏三端同屏实时联动！

---

## 四、推荐 3 分钟答辩演示剧本（完整展现双端均势）

1. **剧本一（手机发起 → 手表 1 秒元认知反转 · 致敬论文 Fig.3）**：
   - 手机提交「布莱顿海滩乐高龙」图文 → V1 因文字写海滩、图在室内拍摄而保守输出 `待核实` → 手表外圈亮起琥珀光环并弹出 **`⚡ 带回家后补拍`** → **轻点手表芯片 1 秒触发 V2 增量辩论** → Believer 与 Skeptic 达成共识，双端瞬间翻转为 **`证据支持`**，手机端高亮 V1→V2 跨端 Diff！
2. **剧本二（无手机态 · 手表独立语音首核）**：
   - 模拟聚餐听长辈说“白醋泡鸡蛋加柠檬水根治糖尿病” → 无需手机，直接点击手表中央声波球一键发起 → MAR 调用循证医学专家画像与 WHO 权威辟谣源 → 手表 3 秒三连急震 + 珊瑚红预警 **`健康谣言·勿信`**，手机端同步沉淀科普链接方便转发家人！
3. **剧本三（视觉取证 ELA 热力图 + pHash 旧图溯源 + 离线韧性）**：
   - 手机核验「暴雨地铁旧图」触发 pHash 历史档案命中与腕上「暂缓转发」护栏；核验「跨海大桥断裂」并在手机端**一键切换原图 / ELA 压缩误差取证热力图**直观展示局部拼接高异常区；开启手表飞行模式演示离线幂等队列与断网恢复不重复建版。

---

## 五、工程目录与测试构建

```text
zhiyu/
├── engine/         # MAR 多智能体核心引擎（领域角色、视觉取证、路由检索、元认知辩论、三维裁决）
├── backend/        # Starlette/Uvicorn 统一后端（REST /api/v1/* + WebSocket /ws + SQLite 版本与幂等存储）
├── web/            # 旗舰级桌面双端真机外壳展示台 & MAR 实时辩论大屏
├── apps/mobile/    # 真实 Android 手机端 Kotlin 源码（底部三栏、ELA 切换、MAR 剧场、系统分享）
├── apps/watch/     # 真实 Wear OS 圆屏手表端 Kotlin 源码（纯黑 AMOLED、自绘弧形光环、声波球、1秒芯片）
├── protocol/       # 手机与手表共享 API 客户端、主题绘制原语与离线幂等队列
├── apk/            # 已签名校验的可安装 zhiyu-phone.apk 与 zhiyu-watch.apk
├── contracts/      # OpenAPI 3.1 正式接口契约
├── demo/           # 6 套日常多模态样例图卡、权威快照与双模拟器实测截图
├── tests/          # 端到端 pytest 自动化测试套件
└── tools/          # 离线 APK 构建脚本与双模拟器自动化验收脚本
```

- 运行端到端自动化测试（11 项全覆盖）：`python -m pytest tests/test_zhiyu.py -v`
- 运行实机性能剖析与调优基准测试：`python tools/benchmark_performance.py`
- 重新编译签名双端 APK：`python tools/build_apks.py phone watch`
- 运行双模拟器全流程验收并重新截屏：`python tools/verify_emulators.py`

### 核心软件工程设计模式与质量架构
- **Strategy 策略模式**：在线 DeepSeek 引擎（`deepseek-mar-live`）与本地混合引擎（`mar-hybrid-local`）无缝切换，以及 `fast(1轮)/default(2轮)/deep(3轮)` 分级推理策略。
- **State / Event-Versioned 状态演进模式**：`V1 → V2 → Vn` 跨端增量证据状态机，确保多端乱序与离线补证不丢数据、不覆盖新版本。
- **Facade + Flyweight/LRU Cache 外观与内容寻址缓存模式**：`visual_forensics.py` 统一封装 OCR/ELA/dHash，并通过 SHA-256 内容寻址缓存消除 V1→V2 重复视觉计算。
- **Observer / Pub-Sub 观察者模式**：`WebSocketHub` 跨线程安全广播流式进度与震动等级，结合 UDP 广播应答器实现零配置设备自动发现。
- **Repository + Idempotent Unit-of-Work 仓储与幂等防重模式**：SQLite WAL 模式 + 复合索引 + `writes` 表请求指纹校验，同键幂等返回、异体 409 拦截。

---

## 六、合规与学术诚信说明
- MAR 原论文框架（领域角色、元认知辩论、动态外部核验）与本队新增工作（跨终端人机协同 1 秒微决策介入、视觉 ELA/OCR 桥接、事件版本化与证据充分度保守拒判、Android + Wear OS 工程实现）边界清晰区分。
- 预置测试图卡均为人工合成测试样例或公开可验证权威摘录（诺奖官网摘录保留 SHA-256 完整性校验），不以虚构案例冒充真实突发新闻；原论文表 1–3 数据不作为本应用中文实测成绩。
