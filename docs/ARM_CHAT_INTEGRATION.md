# 語音／LLM、3D 手臂與資料庫連動

更新於 2026-12-01。這是目前模擬實作；沿用 [ARM_API_V1.md](ARM_API_V1.md)，不控制實體手臂。

## 啟動與操作

在 Ubuntu-D 執行：

```bash
cd /mnt/d/Robotics/project_a_ws
source /opt/ros/humble/setup.bash
colcon build --base-paths src --symlink-install --packages-select workbench_interfaces project_a_arm_node project_a_llm
source install/setup.bash
python3 scripts/chat_demo.py
```

開啟 http://localhost:8765。demo 現在會自動啟動 state（3D 連動）、arm_sim、chat，使用資料庫副本及隔離 domain 88。舊程序必須先結束再重開。若自行啟動主控台，先選「3D 手臂連動」啟動 state，再啟動 3D 手臂與 Jarvis；不必勾舊命令轉接。state 手動等效參數為 `--ros-args -p arm_tracking:=true -p simulate_motion:=false`。

選擇使用者，先文字測試「幫我把我的筆拿到工作檯桌面」，觀察辨識、取物、移動、放置與退回。再用 Jarvis 原本的連續語音操作，ASR 產生的文字會走同一個執行流程。聲紋身分模式也沿用原本逐輪身分解析。

可依序測「拿我的橡皮擦到桌面」、「清理桌面」、「我的筆在哪裡」。清理桌面會逐件等待完成；最後一件完成後才回覆／播報。可在 3D 頁增加 vision_sec、motion_sec、gripper_sec，或注入錯誤。主控台保留三種模式：

| state 模式 | 動作行為 |
| --- | --- |
| arm_simulation／3D 連動 | v1 執行、等待回報、按里程碑更新 DB |
| simulation／即時資料模擬 | 立即更新 DB，不驅動手臂 |
| normal／一般派送 | 舊 arm/command，只派送，不確認完成 |

不要混用即時資料模擬與 3D 世界。單獨測舊 Agent 的 legacy 轉接仍只支援逐筆派送；完整等待與批次調度由 Jarvis Chat 提供。

## 完整流程

```mermaid
sequenceDiagram
  participant U as 使用者／ASR
  participant C as Chat＋LLM
  participant S as State／Inventory
  participant A as Arm Simulator
  participant D as SQLite
  U->>C: 文字＋本輪使用者身分
  C->>S: workbench_action 對應 Inventory 請求
  S->>D: 查來源、目的地與歸位規則
  S-->>C: tasks＋arm_backend=v1_sim
  loop 每一件物品
    C->>A: v1/command handover
    A-->>S: accepted（完整 request）
    S->>D: arm_receipts 任務帳本
    A-->>C: object_found／phase_changed
    A-->>S: pick_completed
    S->>D: 來源 → GRIPPER
    A-->>S: place_completed verified=true
    S->>D: GRIPPER → 目的地
    A-->>S: task_completed
    S-->>C: workbench/arm_result（已提交交易）
  end
  C-->>U: 模擬完成／部分完成／錯誤，最終 TTS
```

`chat_arm.py` 在工作執行緒等待，ROS spin 可繼續處理事件。每件最多 90 秒（接近整批期限時縮短），另留最多 5 秒等待資料庫回執；每批最多 300 秒。模型推論保留原本 120 秒預算，工具等待不吃掉推論預算。語音處理保持等待，不因機械延遲進入閒置待機；四秒後可先播報處理中。

派送前必須有三秒內的心跳，IDLE、空夾爪。BUSY／FAULT／ESTOP／離線不排入隱藏佇列。完成事件可能早於狀態心跳，批次下一件最多等兩秒讓心跳更新。失敗立即停止後續項目，同輪不自動追加／重試寫入動作。處理中對話維持既有單輪互斥；緊急停止請按 3D 頁控制，不依賴語音插話。

## JSON 與對接

跨組接入時可沿用 [交付傳輸範例](NODE_API_CONTRACTS.md#交付傳輸範例)，其中以同一筆 `request_id` 串起 Inventory 規劃、手臂命令及資料庫終態。

原 Inventory.srv 型別不變。3D 連動模式的動作規劃結果新增：

```json
{"tasks":[{"object_id":"P01","source_location":"A","target_location":"左交付區"}],"arm_backend":"v1_sim"}
```

Chat 發到 `/project_a/arm/v1/command`（std_msgs/String JSON）：

```json
{"schema_version":"1.0","request_id":"example-001","command":"handover","sent_at":1795392000.0,"timeout_sec":90,"user_id":"U_A","object_id":"P01","source_location":"A","target_location":"左交付區"}
```

sent_at 必須換成實際 Unix 秒；request_id 為每個意圖的新 ID。accepted 事件新增 `request`，內容是通過驗證的完整命令。直接從 3D HTTP 頁操作也發布這個事件，因此在連動模式下同樣會更新 DB。

新增 `/project_a/workbench/arm_result`：state 發布，Chat 訂閱；std_msgs/String，Reliable、Volatile、depth=100。每個可追蹤事件提交 DB 交易後發布；不是手臂直接發布。

```json
{"schema_version":"1.0","boot_id":"simulator-boot-uuid","request_id":"example-001","simulated":true,"execution":"completed","outcome":"SUCCEEDED","error":null,"database_location":"左交付區","terminal":true,"milestone":"task_completed","physical_completion":false}
```

execution 為 running／completed／failed／tracking_error／uncertain；outcome、milestone 在 accepted 或離線回執可能不存在。error 可以是手臂 `{code,message}` 物件、追蹤錯誤字串或 null。accepted 的回執為 running，terminal=false。Chat 只把 completed 終態當作成功。

Chat action_result／模型工具結果為原 tasks，加 `execution=simulated_completed|incomplete`、`receipts`、`remaining`、`physical_completion=false`。receipts 含每個已嘗試項目的 object_id、回執；remaining 是尚未嘗試的項目數。離線／忙碌為 unavailable，拒絕為 rejected，等不到回執為 uncertain；這些都不是完成。讀取 Inventory 的模型工具結果另附 `arm` 最新快照與 `online`，模型可回答目前狀態。trace 新增 arm_dispatch、arm_progress；主控台工具監控可查看 request_id、phase 和錯誤。

## 資料一致性與恢復

- accepted 核對 DB 來源；place 要求當前為 GRIPPER。來源不符回 DATABASE_SOURCE_CONFLICT 並要求 cancel，不覆寫 DB。
- pick_completed 記 GRIPPER；verified 的 place_completed 記目的地。即使之後退回階段被取消，仍保留已確認的目的地。
- 取物前失敗保留來源；停止時確認仍持物記 GRIPPER；已釋放但放置未確認記 UNKNOWN。
- DB 更新使用來源比對，若被外部修改則 DATABASE_LOCATION_CONFLICT，取消該任務。追蹤活動期間 Inventory 拒絕其他寫入，查詢仍可用；不要從 CLI／SQLite 同時改庫。
- arm_receipts 以 boot_id＋request_id 持久記錄，seq 去重；重播不重複搬動或寫入。手臂仍只有單次啟動內的命令快取，不具跨重啟 exactly-once 保證。
- 三秒未收到手臂心跳或 boot_id 改變，活動任務標 uncertain，相關物品記 UNKNOWN。state 自己重啟也將未結案任務標 UNKNOWN，不重新執行。
- Chat 失聯／等待逾時會送 cancel，但不把送出 cancel 當作已停止；先看 3D 狀態。DB 回報遺失不盲目重送搬運。
- UNKNOWN／GRIPPER 是物品目前位置標記，不是可搬入的儲位，不新增為 home_location。故障需先人工確認；持物先在 3D 頁解除鎖定後用 place 放到已知儲位。UNKNOWN 確認位置後用明確「登記位置」修正，空夾爪且閒置時重新載入工作台快照。
- 此追蹤器只接受 simulated=true。實機接入需另行設計視覺證據、持物可靠性與恢復協議，不能把本模擬真值直接視為實體證據。

## 驗證入口

下方標日期的舊制驗收保留當時的配置。現行位置和示範物品見[工作台位置規格](WORKBENCH_LOCATION_SPEC.md)與[預設物品規格](WORKBENCH_DEFAULT_INVENTORY.md)。

```bash
python3 -m pytest src/project_a_llm/test/test_arm_sim.py src/project_a_llm/test/test_arm_tracking.py src/project_a_llm/test/test_chat_core.py src/project_a_llm/test/test_chat_actions.py -q
python3 src/project_a_llm/test/arm_chat_live_smoke.py
PROJECT_A_TEST_ARM=1 python3 src/project_a_llm/test/jarvis_live_smoke.py
```

文字整合測試使用 domain 95、19065/19067/19068，語音測試 domain 87、18767/18769，全部用資料庫副本。語音測試以 Windows TTS 合成測試音訊送入私有 PulseAudio 裝置，經真實 KWS／ASR／LLM／ROS／最終 TTS，不錄製現場麥克風。

### 早期 3D 連動與語音驗收

Ubuntu-D colcon 建置成功；手臂、追蹤、模型工具及語音單元測試共 60 項通過。真實 Qwen／ROS 測試通過單件拿取、兩件逐次清桌、找不到物品不更新目的地；語音測試通過喚醒、ASR、延遲搬運、DB 確認、最終 TTS、打斷播報、追問與回待機。額外以 `PROJECT_A_TEST_ARM_TRACKING=1 python3 src/project_a_llm/test/arm_sim_live_smoke.py` 驗證急停持物、恢復放置、重播與 DB 一致性。新版 chat_demo 已在另一個隔離 domain 驗證自動啟動三個節點及主控台模式。

所有寫入測試使用臨時副本；測試程序與虛擬音訊裝置已關閉。未測試現場麥克風、實體攝影機或機械手臂；3D 模型的視覺驗證沿用手臂獨立測試結果，本次主要驗證跨節點閉環。

### 2026-11-30 三人工作台驗收紀錄

以下記錄早期三人配置。現行配置和結果見 [兩區兩位使用者驗收](#兩區兩位使用者驗收)。

| 項目 | 實際結果 |
| --- | --- |
| 配置與 SQLite 遷移 | 本機正式庫由 2 人、6 個位置升級為 3 人、10 個位置。原有 3 筆物品與歸位規則已核對，當時 C 區空置。舊版通用交付位置會對應前交付區，已以遷移測試驗證。備份檔為 `data/workbench.before-abc.sqlite3`。 |
| 建置與功能測試 | Ubuntu-D 的 `workbench_interfaces`、`project_a_llm` 建置成功。功能測試 83 項通過，完整 Flake8／PEP 257 檢查仍回報格式問題。 |
| ROS 和 SQLite | `arm_sim_live_smoke.py` 通過 normal 派送與 3D 連動測試。連動模式逐一驗證左、前、右交付區的 v1 事件、資料庫寫回與 Inventory 查詢。急停持物、恢復放置及事件重播也通過。 |
| Jarvis | `arm_chat_live_smoke.py` 使用資料庫副本切換為 `U_C`，由 C1 把測試膠帶 T01 搬到右交付區，取得 `simulated_completed` 與已提交的資料庫位置。含糊的交付要求會請使用者選擇方向。 |
| 介面 | 瀏覽器核對主控台和 3D 視窗的配置與方向，查驗十個來源／目的地選項及兩個 Jarvis 身分選單。 |

搬運寫入驗收使用臨時資料庫副本。第三位使用者的真人聲紋、實體手臂、現場座標與感測器仍待測試。位置 ID 詳見 [節點 API](NODE_API_CONTRACTS.md#位置與使用者)。

### 三區多物品驗收紀錄

以下記錄上一版三區配置。

本機資料庫已將舊格位合併成 A、B、C，並更新既有物品的目前位置和歸位區。A 收納筆 P01 和橡皮擦 E01，B 收納尺 R01，C 收納計算機 CAL01。七個現行位置含三個收納區、工作檯桌面與三個交付區。合併前備份為 `data/workbench.before-zone-merge.sqlite3`。

Ubuntu-D 建置成功，84 項功能測試通過。ROS 整合測試用副本確認 Inventory 能在 A 查到兩件物品，也能把筆放回已有橡皮擦的 A 並寫回 SQLite。左、前、右交付區仍可逐一搬運和查詢。瀏覽器確認 3D 的來源與目的地各有七個選項，A 區同時顯示兩件物品。實體手臂與現場驗收仍待進行。

Jarvis 文字整合測試確認清桌會將筆和橡皮擦逐件放回同一個 A 區。切換為 `U_C` 後，「請把我的計算機拿到右交付區」會從 C 派送 CAL01，收到模擬完成與 SQLite 寫回確認。

### 兩區兩位使用者驗收

2026-12-01，本機正式庫合併回 A／B，使用者統一登記為員工A `U_A`（A 區：筆 P01、橡皮擦 E01）與員工B `U_B`（B 區：尺 R01、計算機 CAL01）。SQLite 遷移保留既有四個物品 ID，將計算機轉給 `U_B`，並把其登記位置及預設歸位區改成 B。資料庫通過完整性與外鍵檢查，備份位於 `data/workbench.before-ab.sqlite3`。

Ubuntu-D 建置成功，84 項功能測試通過。現行工作檯、兩個收納區和三個交付區共六個位置。實體手臂及現場聲紋仍待驗收。

三個交付區均通過 ROS 搬運、SQLite 寫回及 Inventory 查詢驗證。3D 瀏覽器確認選單有六個位置，A 與 B 各顯示兩件物品。

Jarvis 的手動和測試身分選單均顯示兩位使用者，已移除的帳號在建立會話及切換測試身分時均遭拒。以 `U_B` 說「請把我的計算機拿到右交付區」後，模擬手臂從 B 搬運 CAL01，並收到 SQLite 完成回執。
