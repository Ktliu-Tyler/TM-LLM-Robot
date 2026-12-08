# Project A 現行節點完整架構與流程

更新於 2026-12-01。依本機工作區原始碼整理。對接格式見 [NODE_API_CONTRACTS.md](NODE_API_CONTRACTS.md)。本檔內含 Mermaid 總圖、節點職責、時序與部署說明。

可收納多件物品的 A／B 兩區及交付流程驗收見 [兩區兩位使用者驗收](ARM_CHAT_INTEGRATION.md#兩區兩位使用者驗收)。可下載 [現行架構 SVG](JARVIS_ARCHITECTURE.svg) 或 [PNG](JARVIS_ARCHITECTURE.png)。

## 1. 全系統總圖

### 1.1 主要操作路徑：Jarvis 連續語音對話

目前以連續對話為主要入口。新版 `scripts/chat_demo.py` 自動啟動 admin、state（3D 連動）、arm_sim、chat；在控制室選擇使用者並啟用 Jarvis 語音即可操作。下圖是現行可執行的模擬閉環，實體機械手臂尚未接入。

```mermaid
flowchart TB
  U[使用者連續語音] --> W[chat_audio_worker 子程序\nJarvis 喚醒＋ASR]
  W --> C[workbench_chat\n會話記憶＋當輪身分＋工具執行]
  I[mock_speaker_identity\n獨立模擬聲紋與方向] -->|speaker/identity，可選| C
  V[組員 speaker_identity\nWindows worker 比對聲紋] -->|identity 身分、recognition 分數、direction 方位| C
  C <-->|推論與工具選擇| L[Ollama LLM]
  C <-->|Inventory Service\n查詢與搬運規劃| S[workbench_state\n資料驗證＋arm_tracking]
  C --> X[chat_arm\n逐件派送與等待，Chat 內部模組]
  X -->|arm/v1/command：handover| A[workbench_arm_sim\n辨識延遲＋取物＋移動＋放置]
  A -->|arm/v1/event：進度與里程碑| X
  A -->|arm/v1/state：10 Hz 心跳| X
  A -->|arm/v1/event＋state| S
  S <-->|物品位置＋arm_receipts 任務帳本| D[(SQLite)]
  S -->|workbench/arm_result：DB 交易後回執| X
  X -->|整批成功或部分失敗| C
  C --> T[VoiceLoop＋Windows TTS\n等待提示／最終回覆]
  T --> U
  UI[控制室 8765\n內嵌對話 8767／3D 8768] -->|啟停節點／啟用語音| C
  UI -->|3D 控制頁：停止／恢復| A
  S -->|workbench/state| UI
```

連續對話的 `pick`／`place`／`restore`／`tidy` 是工作台業務動作，先由 Inventory 算出物品與來源／目的地，再由 Chat 轉成手臂 **handover**。例如「幫我拿我的筆」是完整搬到桌面，並非只夾起停在空中。手臂低階 `pick`／`place` 可在 3D 頁或 API 分別測試。`set_home` 設定物品歸位位置，與手臂 `home` 回待命姿態不同。

身分來源可由對話頁「略過聲紋身分檢查（測試）」暫時改為指定手動使用者，透過 Chat `/api/identity` 套用；不停止聲紋發布節點，也不修改其他會話。切換清除模型歷史，下一輪才生效。未指定的手動模式可精確核對口述姓名後綁定，聲紋模式則不以口述姓名覆寫觀測。

同一輪會等待手臂與資料庫回報，多件逐一執行。執行中維持單輪互斥，急停使用 3D 控制頁。真實聲紋由組員節點提供，預設只發揮身分辨識，方位顯示未提供。設定方式見 [真實聲紋整合](VOICE_DETECT_INTEGRATION.md)。

### 1.2 全部節點與相容入口

新增 [手臂 v1 契約與 3D 模擬](ARM_API_V1.md) 及 [LLM／語音／資料庫連動](ARM_CHAT_INTEGRATION.md)。3D 連動模式已由 Chat 逐件派送、state 接收事件更新 DB，再回報 Chat；實體手臂尚未整合。

實線為已實作路徑，虛線為外部待接功能。Chat 與舊 Agent 是替代模式，不應同時處理同一輸入。

```mermaid
flowchart TB
  subgraph WIN[Windows]
    WEB[瀏覽器控制室]
    MIC[預設麥克風]
    OUT[喇叭或耳機]
    WTTS[Windows 中文 TTS]
    VDW[voice-detect / Windows 聲紋 worker]
  end
  subgraph WSL[Ubuntu-D / ROS 2 Humble]
    AD[workbench_admin / HTTP 8765]
    MS[workbench_mock_speech]
    MN[workbench_microphone / 單次 ASR]
    ID[mock_speaker_identity / 模擬身分與方向]
    VD[speaker_identity / 管理 Windows worker]
    VDT[Topic: speaker/recognition 與 direction]
    IN[Topic: /project_a/agent/input]
    IT[Topic: /project_a/speaker/identity]
    subgraph CHAT[workbench_chat / HTTP 8767]
      CV[VoiceLoop / 喚醒與對話狀態機]
      AW[chat_audio_worker 子程序 / KWS + ASR]
      CC[會話管理 / 當輪身分 / 工具呼叫]
      CA[chat_actions / 手臂命令轉換]
    end
    OLD[workbench_agent / 舊版單次指令]
    OL[Ollama / HTTP 11434]
    ST[workbench_state / Inventory Service]
    DB[(SQLite 工作台資料庫)]
    CLI[inventory CLI / 非 ROS 節點]
    SNAP[Topic: /project_a/workbench/state]
    MON[workbench_monitor / WSLg 視窗]
    RES[Topic: /project_a/agent/result]
    TRACE[Topic: /project_a/chat/trace]
    ARM[Topic: /project_a/arm/command]
    SIM[workbench_arm_sim / 3D HTTP 8768]
    V1[arm/v1 command / control / event / state]
    SP[Topic: /project_a/speech/command]
    SN[workbench_speaker]
    LOG[ROS /rosout + 子程序 stdout/stderr]
  end
  ROB[外部手臂執行器 / 待整合]
  WEB <-->|HTTP| AD
  WEB <-->|內嵌頁直接 HTTP| CC
  AD -->|test/utterance| MS
  MS --> IN
  AD -->|stdin 錄音要求| MN
  MN -->|stdout MIC_STATUS| AD
  MIC -->|WSLg RDPSource / parec| MN
  MIC -->|WSLg RDPSource / parec| AW
  MN --> IN
  IN --> CC
  IN --> OLD
  AD -->|啟停 / 原子參數設定| ID
  IT -->|即時觀測| AD
  ID --> IT --> CC
  AD -->|啟停| VD
  VD <-->|啟動與 JSON Lines| VDW
  VD --> VDT --> CC
  VD --> IT
  VDT --> AD
  CV <-->|stdin/stdout JSON Lines| AW
  CV -->|內部 submit / 不繞 agent/input| CC
  CC <-->|HTTP /api/chat 串流| OL
  OLD <-->|HTTP /api/chat 非串流| OL
  CC <-->|Inventory Service| ST
  OLD <-->|Inventory Service| ST
  ST <--> DB
  CLI <--> DB
  ST --> SNAP
  SNAP --> MON
  SNAP --> AD
  CC --> CA
  CA -->|一般派送相容模式| ARM
  OLD --> ARM
  ARM -.-> ROB
  ARM -->|選用舊命令轉接| SIM
  AD -->|啟停| SIM
  WEB <-->|3D 操作與監控| SIM
  SIM <--> V1
  CC -->|3D 連動 handover| V1
  V1 -->|event 與 state| ST
  V1 -->|進度與心跳| CC
  ST -->|workbench/arm_result 已提交 DB| CC
  ROB -.->|確認完成後可呼叫 move 登記 / 尚無自動回報節點| ST
  CC --> RES --> AD
  OLD --> RES
  CC --> TRACE --> AD
  OLD --> SP --> SN --> WTTS --> OUT
  CC -->|僅 agent/input 進入的輪次| SP
  CV -->|內部 TTS 產 WAV / 可中斷播放| WTTS
  WTTS -->|WAV / WSLg paplay| OUT
  LOG --> AD
```

圖中的 Topic 方塊是通訊管道，不是額外節點。VoiceLoop、chat_actions 是 Chat 程式內模組；chat_audio_worker 是 Chat 管理的子程序，也沒有自己的 ROS 節點名稱。

## 2. 節點職責與啟動入口

Project A 的 Python 節點使用 `ros2 run project_a_llm <入口>`。真實聲紋從兄弟套件執行 `ros2 run voice_detect_node speaker_identity`。控制室將它標成 `voice_detect`。互通節點須使用同一個 ROS_DOMAIN_ID。各入口及原始碼見[現行程式索引](CURRENT_WORKSPACE.md#節點入口與檔案)。

| 入口 / ROS 節點 | 接收內容 | 處理與輸出 |
| --- | --- | --- |
| admin / workbench_admin | HTTP 8765、快照、結果、trace、rosout | 管理子程序、顯示資料與日誌；發送測試文字；用 stdin 觸發單次錄音 |
| mock_speech / workbench_mock_speech | test/utterance | 檢查 ID 與文字後原樣轉發 agent/input，不做 ASR |
| microphone / workbench_microphone | Windows 音訊、Enter 或管理端錄音要求、可選 WAV | Qwen3-ASR-1.7B → ICU 繁體化 → agent/input；與聲紋獨立 |
| mock_speaker / mock_speaker_identity | ROS 參數 user_id、location、azimuth_deg | 每 0.5 秒發布模擬聲紋與方位；目前不接收音訊 |
| voice_detect_node speaker_identity / speaker_identity | Windows 麥克風、本機 profile | 管理 Windows worker，發布 identity、recognition、direction。缺少方位仍會發布身分 |
| chat / workbench_chat | agent/input、identity、HTTP 8767、內部 Jarvis ASR 文字 | 結合對話記憶、當輪身分、方向與文字；Ollama 工具循環、Inventory、手臂派送、結果與 trace |
| agent / workbench_agent | agent/input | 舊版句型／Qwen 工具選擇，單次 Inventory 查詢或動作；結果、語音與手臂命令。不消費聲紋 Topic |
| state / workbench_state | Inventory Service、可選 arm/v1/event 與 state | 查詢、規劃、發布快照；3D 連動時依里程碑更新位置及持久任務帳本、回報 arm_result；舊即時模擬直接更新位置 |
| monitor / workbench_monitor | workbench/state | WSLg 圖形化物品分布，沒有業務請求 API |
| speaker / workbench_speaker | speech/command | Windows 已安裝中文語音依序播放；不發布播放完成 Topic |
| arm_sim / workbench_arm_sim | arm/v1/command、control、快照；可選舊命令 | 3D 模擬延遲與故障、發布 event/state；DB 由 state 依回報更新 |

Ollama、SQLite、Windows TTS、parec/paplay 不是本套件 ROS 節點。`plan` 與 `inventory` 是 CLI；其他組員應透過 ROS 契約對接，避免依賴 SQLite 檔案格式或直接改正式資料庫。

## 3. 文字、聲紋與模型如何結合

```mermaid
sequenceDiagram
  participant ID as 真實或模擬聲紋節點
  participant ASR as ASR或文字發布端
  participant C as Chat
  participant L as Ollama
  participant S as State
  ID->>C: identity 身分、recognition 分數與 direction 方位
  ASR->>C: 連續語音文字與收音結束時間，或 agent/input
  C->>C: 固定當輪actor與speaker_context
  C->>C: 取得此會話內該使用者的歷史
  C->>L: 系統規則＋身分方向＋歷史＋當輪文字
  opt 需要查詢或動作
    L-->>C: tool_calls
    C->>C: 驗證工具白名單與參數
    C->>S: Inventory Request
    S-->>C: ok / result_json / error
    C->>L: role=tool 結果
  end
  L-->>C: 最終回答
  C->>C: 保存該使用者歷史
  C-->>ASR: agent/result（發布給訂閱者）
```

預設用手動身分。主控台切到 `speaker_source=voice_detect` 後，Jarvis 只接納真實聲紋觀測，經 profile 對應表及 Inventory 查核後取得工作台 `user_id`。文字入口取提交前 3 秒的觀測，連續語音依發話結束時間近似配對。未知、過期或未登記使用空 actor。方位角是相對麥克風的方向。

目前兩個收音程序各自擷取音訊，以時間近似配對。多人同時發話、真人辨識與方位精度仍需現場驗收。

每個 HTTP 會話內按 user ID 分開模型歷史，最多 32 位、每位 10 輪；未知身分不保存個人歷史。ROS 輸入另按 actor 分配會話。監控頁的 turns 仍會顯示各輪資料，這不是使用者存取權限系統；歷史只在 RAM，節點重啟消失。

## 4. Jarvis 連續語音流程

```mermaid
flowchart LR
  START[HTTP voice start] --> LOAD[載入 ASR / KWS]
  LOAD --> WAIT[waiting_wake]
  WAIT -->|名字或手動wake| LISTEN[listen / 收音]
  LISTEN --> ASR[ASR繁體文字]
  ASR -->|一般句子| TURN[Chat submit / 模型與工具]
  TURN --> TALK[最終TTS播放]
  TALK -->|播完或名字打斷| LISTEN
  ASR -->|任務結束| WAIT
  LISTEN -->|閒置逾時| WAIT
  START -->|stop| OFF[關閉音訊程序]
```

實際 stop 可在運行中要求；它停止後續收音與播放，但已送出的模型／工具輪次可能繼續完成。只有待機及最終 TTS 階段接受喚醒；ASR、模型、工具與等待提示期間不能靠名字取消任務。閒置預設 60 秒。

Jarvis 使用獨立 worker（預設 Qwen3-ASR-0.6B）並在 Chat 內直接 submit；不走 microphone 節點、不發布該段文字至 agent/input。它的 TTS 在 VoiceLoop 內產生 WAV 並播放，可中斷。相對地，agent/input 進入 Chat 的輪次才發布 speech/command，由 speaker 播放；HTTP 純文字不自動發該語音命令。

## 5. 搬運、登記與完成狀態

```mermaid
sequenceDiagram
  participant C as Jarvis Chat
  participant S as State
  participant D as SQLite
  participant R as 3D手臂模擬器
  C->>S: pick/place/restore/tidy
  S->>D: 檢查唯一物品、來源、目的地、歸位規則
  alt arm_tracking=true：目前主要模式
    S-->>C: tasks + arm_backend=v1_sim
    loop 每件物品，前一件完成才派下一件
      C->>R: arm/v1/command handover
      R-->>S: accepted，包含完整request
      S->>D: 建立任務帳本
      R-->>C: object_found、phase_changed、state
      R-->>S: pick_completed
      S->>D: location = GRIPPER
      R-->>S: place_completed，verified=true
      S->>D: location = 目的地
      R-->>S: task_completed
      S-->>C: workbench/arm_result，交易已完成
    end
    C-->>C: LLM 整理結果，VoiceLoop 最終播報
  else simulate_motion=true：舊即時資料模擬
    S->>D: 同一交易更新整批location
    S-->>C: tasks + simulated=true
    S-->>C: workbench/state 新快照
    Note over C,R: 不發布實體手臂命令
  else 兩參數皆false：舊一般派送
    S-->>C: tasks，尚未更新位置
    C-->>R: arm/command 每件物品一筆
    Note over C,R: 此相容路徑不等待v1完成回報
    R->>S: 外部確認完成後可用move登記（待整合）
    S->>D: 更新登記位置
    S-->>C: 新快照
  end
```

`set_home` 只改預設收納位置，`move` 只改目前登記位置，兩者不是搬運指令。`place` 可放原始儲位、Workbrench、Place_L 或 Place_R；`pick` 預設拿到 Workbrench；`restore` 回當前資料庫登記的 home_location；`tidy` 只處理 Workbrench 上的物品。節點共用[工作台位置規格](WORKBENCH_LOCATION_SPEC.md)與[預設物品規格](WORKBENCH_DEFAULT_INVENTORY.md)。

一般模式的「已派送」不代表完成。主要的 3D 連動模式已有 v1 狀態、失敗、取消與急停回報，以及資料庫確認；仍使用 JSON Topic，沒有 ROS Action server，也沒有實體感測驗證。取放失敗、持物及位置不確定的處理見 [ARM_CHAT_INTEGRATION.md](ARM_CHAT_INTEGRATION.md)。

## 6. 部署與測試邊界

Ubuntu-D 工作區 `/mnt/d/Robotics/project_a_ws`；Windows 對應 `D:\Robotics\project_a_ws`。admin 與 chat 只監聽 127.0.0.1，分別預設 8765、8767，瀏覽器透過 WSL localhost 轉送存取。對接其他電腦時應使用 ROS 網路／domain 配置，不能假設上述 HTTP 已開放遠端存取。

admin 分別顯示正式、模擬與監控節點。聲紋區可設定 Windows 裝置、辨識參數及 profile 對應，透過 Jarvis 的 ROS 參數服務切換下一輪身分來源。也可從終端啟動 `chat --ros-args -p speaker_source:=voice_detect`，避免與 admin 已啟動的 chat 重複。admin 切換 chat／agent 會停止由它管理的另一版本。外部程序由原終端管理。

`scripts/chat_demo.py` 使用資料庫副本與預設 domain 88，自動啟動 state（arm_tracking=true）、arm_sim、chat。主控台模式預設選 3D 連動；直接呼叫 admin API 未提供 mode 時仍保留舊 simulation 預設。對接寫入驗收必須使用副本。

3D 連動的完整時序、回執、延遲與恢復規則見 [ARM_CHAT_INTEGRATION.md](ARM_CHAT_INTEGRATION.md)。上方舊派送時序保留作為 normal 模式對接，不代表連動模式的完成語意。

## 7. 原始碼定位

- [chat_node.py](../src/project_a_llm/project_a_llm/chat_node.py)、[chat_core.py](../src/project_a_llm/project_a_llm/chat_core.py)、[chat_actions.py](../src/project_a_llm/project_a_llm/chat_actions.py)：對話、工具、搬運轉接。
- [chat_voice.py](../src/project_a_llm/project_a_llm/chat_voice.py)、[chat_audio_worker.py](../src/project_a_llm/project_a_llm/chat_audio_worker.py)：內部語音流程。
- [state_node.py](../src/project_a_llm/project_a_llm/state_node.py)、[inventory.py](../src/project_a_llm/project_a_llm/inventory.py)：資料與規則。
- [admin_node.py](../src/project_a_llm/project_a_llm/admin_node.py)、[agent_node.py](../src/project_a_llm/project_a_llm/agent_node.py)：管理與舊入口。
- [SPEAKER_IDENTITY.md](SPEAKER_IDENTITY.md)、[LIVE_CHAT.md](LIVE_CHAT.md)：聲紋與連續語音操作。
