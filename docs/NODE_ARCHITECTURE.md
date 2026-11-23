# Project A 現行節點完整架構與流程

更新：2026-11-23。依本機工作區原始碼整理，包含未提交變更；不是僅依 GitHub 或舊簡報。對接格式見 [NODE_API_CONTRACTS.md](NODE_API_CONTRACTS.md)。本檔內含總圖、節點職責、時序與部署說明，可單獨交付閱讀；圖使用 Markdown Mermaid。

## 1. 全系統總圖

實線為已實作路徑，虛線為外部待接功能。Chat 與舊 Agent 是替代模式，不應同時處理同一輸入。

```mermaid
flowchart TB
  subgraph WIN[Windows]
    WEB[瀏覽器控制室]
    MIC[預設麥克風]
    OUT[喇叭或耳機]
    WTTS[Windows 中文 TTS]
  end
  subgraph WSL[Ubuntu-D / ROS 2 Humble]
    AD[workbench_admin / HTTP 8765]
    MS[workbench_mock_speech]
    MN[workbench_microphone / 單次 ASR]
    ID[mock_speaker_identity / 模擬身分與方向]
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
  CC --> CA --> ARM
  OLD --> ARM
  ARM -.-> ROB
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

共同啟動格式：`ros2 run project_a_llm <入口>`。所有 ROS 節點須使用相同 ROS_DOMAIN_ID。

| 入口 / ROS 節點 | 接收內容 | 處理與輸出 |
| --- | --- | --- |
| admin / workbench_admin | HTTP 8765、快照、結果、trace、rosout | 管理子程序、顯示資料與日誌；發送測試文字；用 stdin 觸發單次錄音 |
| mock_speech / workbench_mock_speech | test/utterance | 檢查 ID 與文字後原樣轉發 agent/input，不做 ASR |
| microphone / workbench_microphone | Windows 音訊、Enter 或管理端錄音要求、可選 WAV | Qwen3-ASR-1.7B → ICU 繁體化 → agent/input；與聲紋獨立 |
| mock_speaker / mock_speaker_identity | ROS 參數 user_id、location、azimuth_deg | 每 0.5 秒發布模擬聲紋與方位；目前不接收音訊 |
| chat / workbench_chat | agent/input、identity、HTTP 8767、內部 Jarvis ASR 文字 | 結合對話記憶、當輪身分、方向與文字；Ollama 工具循環、Inventory、手臂派送、結果與 trace |
| agent / workbench_agent | agent/input | 舊版句型／Qwen 工具選擇，單次 Inventory 查詢或動作；結果、語音與手臂命令。不消費聲紋 Topic |
| state / workbench_state | Inventory Service | 驗證資料與位置規則，查 SQLite、規劃任務；模擬模式更新位置；發布資料快照 |
| monitor / workbench_monitor | workbench/state | WSLg 圖形化物品分布，沒有業務請求 API |
| speaker / workbench_speaker | speech/command | Windows 已安裝中文語音依序播放；不發布播放完成 Topic |

Ollama、SQLite、Windows TTS、parec/paplay 不是本套件 ROS 節點。`plan` 與 `inventory` 是 CLI；其他組員應透過 ROS 契約對接，避免依賴 SQLite 檔案格式或直接改正式資料庫。

## 3. 文字、聲紋與模型如何結合

```mermaid
sequenceDiagram
  participant ID as 模擬聲紋節點
  participant ASR as ASR或文字發布端
  participant C as Chat
  participant L as Ollama
  participant S as State
  ID->>C: speaker/identity 每0.5秒更新
  ASR->>C: agent/input 文字與utterance_id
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

`use_speaker_identity=false` 為預設，使用手動選定／輸入的 user_id。true 時，文字提交當下取最新聲紋觀測，身分固定到該輪結束；來源過期 3 秒、未收到觀測或未知身分時使用空 actor，不退回手動選人。方位角只是相對麥克風的方向，不會自動換算成手臂座標或交付區。

這是時間近似配對，尚無共同 audio_segment_id；辨識過程中換人或多人同時發話，不能保證文字歸屬。真實聲紋模型、音訊共享、聲源定位與精確片段對齊仍待實作。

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
  participant C as Chat或Agent
  participant S as State
  participant D as SQLite
  participant R as 外部手臂端
  C->>S: pick/place/restore/tidy
  S->>D: 檢查唯一物品、來源、目的地、歸位規則
  alt simulate_motion=true
    S->>D: 同一交易更新整批location
    S-->>C: tasks + simulated=true
    S-->>C: workbench/state 新快照
    Note over C,R: 不發布實體手臂命令
  else simulate_motion=false
    S-->>C: tasks，尚未更新位置
    C-->>R: arm/command 每件物品一筆
    Note over C,R: 目前無完成回報Topic或Action
    R->>S: 外部確認完成後可用move登記（待整合）
    S->>D: 更新登記位置
    S-->>C: 新快照
  end
```

`set_home` 只改預設收納位置，`move` 只改目前登記位置，兩者不是搬運指令。`place` 可放預設位置、工作檯桌面或交付區；`pick` 預設拿到工作檯桌面；`restore` 回各自預設位置；`tidy` 只處理工作檯桌面上的物品。

一般模式的「已派送」不代表手臂完成；當前沒有 ROS Action server、取消介面、物理驗證、手臂狀態／失敗回傳及座標查詢 API。架構提案中的這些功能不可當作已部署端點。

## 6. 部署與測試邊界

Ubuntu-D 工作區 `/mnt/d/Robotics/project_a_ws`；Windows 對應 `D:\Robotics\project_a_ws`。admin 與 chat 只監聽 127.0.0.1，分別預設 8765、8767，瀏覽器透過 WSL localhost 轉送存取。對接其他電腦時應使用 ROS 網路／domain 配置，不能假設上述 HTTP 已開放遠端存取。

admin 可管理 state、chat、agent、monitor、mock_speech、microphone、speaker、mock_speaker。聲紋區可套用模擬參數、查看觀測；Jarvis 停止時可選身分來源，下次啟動生效。也可從終端啟動 `chat --ros-args -p use_speaker_identity:=true`，避免與 admin 已啟動的 chat 重複。admin 切換 chat／agent 會停止由它管理的另一版本；外部程序需從原終端停止。

`scripts/chat_demo.py` 使用資料庫副本與預設 domain 88；正式 state 預設 simulate_motion=false，admin 的 state 啟動預設 mode=simulation。對接寫入驗收必須使用副本。

本次僅整理文件，以程式碼核對端點與流程，未重新執行實體音訊或手臂測試。聲紋模擬先前已完成 ROS 傳輸、模型情境、歷史隔離與過期測試；不代表真實辨識或定位已驗證。

## 7. 原始碼定位

- [chat_node.py](../src/project_a_llm/project_a_llm/chat_node.py)、[chat_core.py](../src/project_a_llm/project_a_llm/chat_core.py)、[chat_actions.py](../src/project_a_llm/project_a_llm/chat_actions.py)：對話、工具、搬運轉接。
- [chat_voice.py](../src/project_a_llm/project_a_llm/chat_voice.py)、[chat_audio_worker.py](../src/project_a_llm/project_a_llm/chat_audio_worker.py)：內部語音流程。
- [state_node.py](../src/project_a_llm/project_a_llm/state_node.py)、[inventory.py](../src/project_a_llm/project_a_llm/inventory.py)：資料與規則。
- [admin_node.py](../src/project_a_llm/project_a_llm/admin_node.py)、[agent_node.py](../src/project_a_llm/project_a_llm/agent_node.py)：管理與舊入口。
- [SPEAKER_IDENTITY.md](SPEAKER_IDENTITY.md)、[LIVE_CHAT.md](LIVE_CHAT.md)：聲紋與連續語音操作。
