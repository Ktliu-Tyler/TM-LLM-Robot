# Project A 節點 API、JSON 與對接流程

新增 [手臂 API v1 與 3D 模擬器](ARM_API_V1.md)：/project_a/arm/v1/command、control、event、state 及 8768 模擬 HTTP。[3D 連動規格](ARM_CHAT_INTEGRATION.md) 定義新增 /project_a/workbench/arm_result、accepted.request、Inventory arm_backend 及 Chat 等待完成流程。下方舊命令限制適用 normal 模式；實體手臂尚未整合。

更新：2026-11-23；契約來源為目前本機原始碼（包含未提交修改）。架構總覽見 [NODE_ARCHITECTURE.md](NODE_ARCHITECTURE.md)。本文涵蓋套件自訂 ROS Topic／Service、兩個 HTTP 服務、模型呼叫與內部音訊 IPC；ROS 自動生成的參數服務另列於末節。新手臂回報已在模擬器提供，詳見獨立文件；尚無實體回報整合、真實視覺定位或 ROS Action API。

## 1. 通訊與識別共同規則

| 類別 | 編碼／連線 | 呼叫端應注意 |
| --- | --- | --- |
| 業務 Topic | `std_msgs/msg/String`，`data` 是 JSON 字串 | 本文 JSON 範例是解碼後的 data；發布前 json.dumps，接收後 json.loads |
| Inventory | `workbench_interfaces/srv/Inventory` | ROS 強型別六個字串，並非 HTTP；回覆的 result_json 再解析一次 |
| admin HTTP | `http://localhost:8765` | POST JSON，需 `X-Workbench: 1`；上限 16384 bytes |
| chat HTTP | `http://localhost:8767` | POST JSON，不需 X-Workbench；上限 16000 bytes |
| worker IPC | stdin/stdout UTF-8 JSON Lines | 一行一個 JSON；不是 ROS 或 HTTP |

兩個 Web server 僅接受 Host=localhost:port 或 127.0.0.1:port。admin POST 的 Origin 若存在須等於 http://Host；chat 的 Origin 若存在須為上述任一有效本機來源。正常 JSON 回覆有 Cache-Control: no-store。對接方應送正確型別，不能依賴非法型別一律得到結構化錯誤。

`utterance_id` 是外部每段新發話的唯一 ID；`session_id` 是 Chat 會話 ID；`turn_id` 是 Chat 每輪新產生的 ID；`task_id` 是每筆手臂命令 ID。HTTP／Jarvis 輪次沒有外部 utterance_id，結果以 turn_id 代用。這些 ID 不可互換；完成與否不能只看 HTTP 202 或 status=ok。

## 2. 所有業務 Topic 與 Service 清單

| 完整名稱 | 發布端／Client | 訂閱端／Server | 型別與 QoS |
| --- | --- | --- | --- |
| /project_a/test/utterance | admin、測試端 | mock_speech | String，reliable / volatile / depth 10 |
| /project_a/agent/input | microphone、mock_speech、外部 ASR | chat 或 agent（二擇一） | 同上 |
| /project_a/speaker/identity | mock_speaker | chat、admin | 同上，每 0.5 秒 |
| /project_a/agent/result | chat 或 agent | admin、外部結果接收端 | 同上 |
| /project_a/arm/command | chat 或 agent | 外部手臂端待接 | 同上 |
| /project_a/speech/command | agent、Chat 的 ROS 輸入輪次 | speaker | 同上 |
| /project_a/workbench/state | state | monitor、admin、外部監控 | String，reliable / transient_local / depth 1 |
| /project_a/chat/trace | chat | admin、外部除錯端 | String，reliable / volatile / depth 100 |
| /project_a/workbench/inventory | chat、agent、其他 ROS client | state | Inventory Service，rclpy 預設 service QoS |
| /rosout | ROS logger | admin | rcl_interfaces/msg/Log；admin 訂閱 depth 100，非 JSON 業務協定 |

快照訂閱建議使用 transient_local，才能取得發布端仍存活時保存的最後快照。其餘 Topic 不提供晚加入重播；發送請求前確認訂閱端就緒。Topic 不等於持久佇列。

## 3. 語音／文字輸入：test/utterance 與 agent/input

```json
{"utterance_id":"demo-001","text":"我的筆在哪裡？","user_id":"U_A","target_zone":"UNKNOWN"}
```

| 欄位 | 型別／必要性 | 語意 |
| --- | --- | --- |
| utterance_id | 必填非空 string | 新句子用新 ID；Chat 限 128 字元 |
| text | 必填非空 string | Chat 限 2000 字元，會 strip |
| user_id | 選填 string，預設空 | Chat 限 64 字元；聲紋模式會覆蓋當輪身分 |
| target_zone | 選填 string | 舊輸入保留欄位，未實作依此計算交付位置；不是 azimuth_deg |

mock_speech 只檢查 ID／文字後原樣轉送；無效輸入記 warning，不回結果。microphone 產生 UUID，通常只送前三個欄位。外部 ASR 可直接發布 agent/input，無須透過 mock_speech。

Python 發送方式：

```python
import json
from std_msgs.msg import String
event = {"utterance_id": "demo-001", "text": "我的筆在哪裡？", "user_id": "U_A"}
publisher.publish(String(data=json.dumps(event, ensure_ascii=False)))
```

## 4. 聲紋／方向：speaker/identity

```json
{"user_id":"U_A","location":"front","azimuth_deg":30.0,"timestamp":1795392000.0,"source":"mock"}
```

五個欄位皆必填：user_id 為 ≤64 字元字串；location 為 ≤128 字元位置標籤；azimuth_deg 為有限數字 [-180,180]，前方 0、左正右負；timestamp 為非負有限 Unix 秒數；source 目前只能是字串 mock。bool 不能代替數字。範例時間僅示意，測試發布必須使用當前 time.time()。

空 ID、strip 後空 ID 或 UNKNOWN 視為未知；位置可空。接收端忽略比已保存資料更舊的 timestamp；格式錯誤只記 warning，不替換最後有效觀測。未收到資料、時間在未來或超過 3 秒，當輪 context 為：

```json
{"user_id":"","status":"unavailable"}
```

有效 context 在原觀測多一個 status=recognized 或 unknown。此 status 是 Chat 加入的，不是發布端必要欄位。無置信度、距離、三維座標、音訊片段 ID；source=real 尚不被接受。

Chat 預設不採用此身分，啟動需 `--ros-args -p use_speaker_identity:=true`。以提交文字當下最新觀測配對；當輪固定不變。未知或過期時不沿用舊人、不退回手動身分；不同使用者模型歷史分開。真實辨識端接入前需共同定義音訊片段對齊與來源格式。

## 5. Inventory Service：所有 action

實際型別：

```text
string action
string item
string location
string person
string text
string user_id
---
bool ok
string result_json
string error
```

未使用欄位給空字串。item 可用物品 ID／名稱；person 可用使用者 ID／名稱／@me。@me 以 user_id 解析，text 必須含「我」。text 是驗證依據，不能省略含有物品／位置的原句；非空 item、location、person 需能由文字確認，位置查詢接受同義詞正規化。set_home 更要求明確修改規則的句型。

以下為九種 action 的完整請求範例（陣列僅方便展示；每個物件須個別呼叫 Service，沒有批次 API）：

```json
[
  {"action":"status","item":"","location":"","person":"","text":"查看工作台狀態","user_id":"U_A"},
  {"action":"objects","item":"筆","location":"","person":"@me","text":"我的筆在哪裡","user_id":"U_A"},
  {"action":"users","item":"","location":"","person":"U_B","text":"查詢 U_B","user_id":"U_A"},
  {"action":"pick","item":"P01","location":"","person":"@me","text":"幫我拿 P01","user_id":"U_A"},
  {"action":"place","item":"P01","location":"交付區","person":"","text":"把 P01 放到交付區","user_id":"U_A"},
  {"action":"restore","item":"P01","location":"","person":"","text":"把 P01 歸位","user_id":"U_A"},
  {"action":"tidy","item":"","location":"","person":"","text":"清理桌面","user_id":"U_A"},
  {"action":"set_home","item":"筆","location":"B2","person":"","text":"把筆的預設位置改為 B2","user_id":"U_A"},
  {"action":"move","item":"P01","location":"A1","person":"","text":"將 P01 的位置登記為 A1","user_id":"U_A"}
]
```

| action | 成功 result_json 解碼後 | 副作用與限制 |
| --- | --- | --- |
| status | objects、users、locations 陣列 | 只讀；可受 item/person 篩選 |
| objects | objects 陣列；按 location 查時另有 location | 只讀；A/B 是區域，A1/A2/B1/B2 是格位 |
| users | users 陣列 | 只讀，person 篩選 |
| pick | tasks 陣列或 clarification | 目的地為工作檯桌面；無唯一物品／未知來源可澄清 |
| place | tasks 陣列 | 目的地只能為該物品 home、桌面或交付區，檢查占用 |
| restore | tasks 陣列 | 單件回 home；location 留空 |
| tidy | tasks 陣列 | 只整理桌面；全員或 person 篩選；location 留空 |
| set_home | object_id、home_location、location | 寫預設位置；目前位置不變；桌面／交付區不能作 home |
| move | object_id、previous_location、location | 直接寫目前登記位置，不派送手臂 |

`clarify` 不是合法 Service action。state 沒有手臂執行程序；模擬模式會把 tasks 同一交易寫入 SQLite，結果多 simulated=true，一般模式只回任務。tasks=[] 表示沒有需要搬的任務。Service 沒有 request ID／去重欄位；發生逾時後先查現況，不可假設沒有執行。

成功 response 的 result_json 是**字串**：

```json
{"ok":true,"result_json":"{\"tasks\":[{\"object_id\":\"P01\",\"source_location\":\"A1\",\"target_location\":\"工作檯桌面\"}],\"simulated\":true}","error":""}
```

錯誤與澄清 response：

```json
{"ok":false,"result_json":"","error":"找不到唯一物品，請指定正確的物品 ID。"}
```

```json
{"ok":true,"result_json":"{\"clarification\":\"請指定唯一的物品名稱或編號。\"}","error":""}
```

其餘解碼結果範例：

```json
{"users":[{"user_id":"U_B","name":"小林"}]}
```

```json
{"location":"A","objects":[{"object_id":"P01","name":"筆","owner":"U_A","location":"A1","home_location":"A1"}]}
```

```json
{"object_id":"P01","home_location":"B2","location":"A1"}
```

```json
{"object_id":"P01","previous_location":"工作檯桌面","location":"A1"}
```

Chat 工具層額外檢查身分、單件、明確意圖與參數長度；直接呼叫 state 不會經過 Chat 的限制，不能把 user_id 當身分驗證。Chat 送往 Service 的 text 通常重組為可驗證的結構化文字，set_home 保留原句；move 額外要求原句含登記／記錄／紀錄。

## 6. workbench/state 快照

```json
{
  "objects":[{"object_id":"P01","name":"筆","owner":"U_A","location":"A1","home_location":"A1"}],
  "users":[{"user_id":"U_A","name":"小安"}],
  "locations":[{"location":"A1","zone":"A","capacity":1},{"location":"工作檯桌面","zone":"工作檯桌面","capacity":null}]
}
```

此例節錄資料；實際快照包含所有 rows。capacity=null 為未設定容量上限。location 是資料庫登記位置，不等於相機／手臂即時量測。state 啟動、內部異動提交時發布；每秒檢查外部 SQLite 提交，有改變才重新發布，不是每秒心跳。無 timestamp／版本號欄位，admin 的 received 是它的接收時間。

## 7. arm/command：手臂組對接

```json
{"utterance_id":"demo-001","task_id":"task-uuid","user_id":"U_A","api":"place_object","args":{"object_id":"P01","source_location":"A1","target_location":"工作檯桌面"}}
```

外層六個欄位均由發布端產生，args 三個欄位皆為 string。api 只有 place_object、return_object：pick/place 送桌面或交付區用 place_object，其餘歸位用 return_object。每件物品一筆，沒有批次 ID、姿態、速度、座標、超時或取消欄位。

手臂端需自行把位置名稱對應到校正座標。task_id 為 UUID5，應當作 opaque ID 去重：舊 Agent 種子含 action/utterance/object；Chat 另含 target_location，兩版本不可自行重算後互相比較。去重紀錄須由執行器自行實作，目前尚無執行器。

**舊介面尚無 arm/result、arm/status 或完成 Action。** 新 v1 模擬回報見 ARM_API_V1.md，尚未用於真實完成登記。 本 Topic 的命令不是完成證明。外部確認完成後可以呼叫 Inventory move 登記位置，但目前沒有自動關聯 task_id 的完成確認機制；請與主控組協調再實作，不要自行發布猜測的回報 Topic。

## 8. speech/command 與 agent/result

語音命令：

```json
{"utterance_id":"demo-001","text":"筆在 A1。"}
```

speaker 必須收到非空 text；utterance_id 用於日誌，無完成回覆 Topic、取消或去重協定。Jarvis 自己的語音使用內部播放流程，不經此 Topic；Chat 只有 ROS agent/input 輪次發布此命令。

舊 Agent 結果（不同狀態欄位不同）：

```json
{"utterance_id":"demo-001","status":"ok","tool":"objects","result":{"objects":[{"object_id":"P01","name":"筆","owner":"U_A","location":"A1","home_location":"A1"}]},"message":"筆在 A1。"}
```

```json
{"utterance_id":"demo-002","status":"clarify","message":"請先確認使用者身分。"}
```

```json
{"utterance_id":"demo-003","status":"error","error":"STATE_UNAVAILABLE","message":"這次指令未能完成，STATE_UNAVAILABLE。"}
```

Chat 已執行輪次的結果（**沒有 result 欄位，也沒有固定 error 欄位**）：

```json
{"utterance_id":"demo-001","session_id":"session-uuid","turn_id":"turn-uuid","status":"ok","tool":"chat","message":"筆在 A1。"}
```

Chat 處理失敗時同一結構 status=error，message 是錯誤文字；收到輸入時即拒絕則是：

```json
{"utterance_id":"demo-001","status":"error","message":"ID_CONFLICT","error":"ID_CONFLICT"}
```

Chat 不以 status=clarify 回報澄清，可能用正常回答追問。工具失敗可被模型解釋後仍以 status=ok 結束，因此 status=ok 代表對話輪次正常結束，不能當作搬運成功。工具細節見 trace 的 tool_end／action_result。

### 去重、排隊、逾時

| 行為 | 舊 Agent | Chat |
| --- | --- | --- |
| 同時處理 | 單 worker；最多 16 筆含排隊，超過 QUEUE_FULL | 全節點一次一輪；忙碌直接拒絕，沒有排隊 |
| 相同 ID／內容 | 最近 512 筆成功／澄清回覆重播，不重做／不重播 TTS | ROS 入口快取最近 512 筆完成結果；進行中重送忽略，完成後重播結果 |
| 同 ID 不同內容 | ID_CONFLICT | ID_CONFLICT；fingerprint 包含整個輸入 JSON |
| Service 等待 | discovery 2 秒、response 10 秒 | 同樣 2 秒／10 秒，錯誤文字不同 |
| 模型循環 | 非串流單次解析／回覆 | 每輪最多 6 次模型往返、8 個工具呼叫，120 秒 deadline 檢查及 socket timeout |

快取僅 RAM，重啟不保證去重。HTTP /api/chat 沒有冪等鍵，每次成功提交都產生新 turn_id，不應盲目重送動作。Chat 已啟動語音時會拒絕外部文字輸入（HTTP 與 ROS），直到語音停止。

## 9. Chat trace 與工具執行收據

一般事件外層：

```json
{"seq":3,"timestamp":1795392000.0,"session_id":"session-uuid","turn_id":"turn-uuid","kind":"tool_start","call_id":"1","api":"/project_a/workbench/inventory","request":{"function":{"name":"inventory","arguments":{"action":"objects","item":"筆","person":"@me"}}}}
```

seq 是每會話遞增序號；timestamp 是 Unix 秒。語音事件有 session_id 但沒有 turn_id；接收端不可強制該欄位必填。模型 delta 不發到 trace，而是累加在 HTTP state 的 turns.content／thinking。

| kind | 額外欄位 |
| --- | --- |
| turn_start | model、history_turns |
| model_start | api、step、message_count、think |
| model_metrics | 上游有提供時：total_duration、load_duration、prompt_eval_count、eval_count、eval_duration、done_reason |
| model_end | step |
| tool_start | call_id、api、request |
| tool_validated | call_id、arguments（正規化四個工具字串） |
| tool_end | call_id、result、duration_ms |
| tool_error | call_id、error、duration_ms |
| tool_replay | call_id、arguments |
| arm_dispatch | api、command（完整 arm/command） |
| action_result | action、result（以下收據） |
| turn_end | 無 |
| turn_error | error |
| voice_* | 見第 12 節 phase／事件欄位；例如 voice_wake 含 keyword |

action_result 的 result 在 Inventory 解碼結果上附加：

| execution | 意義 | 額外欄位 |
| --- | --- | --- |
| clarify | 需要澄清 | clarification；此分支直接回工具，不另發 action_result |
| updated | move/set_home 登記已更新 | physical_completion=false |
| simulated | 模擬位置更新 | simulated=true、physical_completion=false |
| dispatched | 已發布手臂命令 | commands 陣列、physical_completion=false |
| noop | 無需搬運 | commands=[]、physical_completion=false |

```json
{"tasks":[{"object_id":"P01","source_location":"A1","target_location":"工作檯桌面"}],"simulated":true,"execution":"simulated","physical_completion":false}
```

## 10. admin HTTP：8765 全部端點

| 方法／路徑 | Request JSON | 成功 HTTP／回覆 |
| --- | --- | --- |
| GET / | 無 | 200 HTML |
| GET /api/state | 無 | 200 管理狀態，格式如下 |
| POST /api/control | {"node":"state","action":"start","mode":"simulation"} | 200 {"ok":true} |
| POST /api/control | {"node":"chat","action":"stop"} | 200 {"ok":true} |
| POST /api/speaker | {"user_id":"U_A","location":"front","azimuth_deg":30.0} | 200 {"ok":true,"config":{"user_id":"U_A","location":"front","azimuth_deg":30.0}} |
| POST /api/record | {"user_id":"U_A"} | 200 {"ok":true}；只代表已觸發 |
| POST /api/send | {"text":"我的筆在哪裡","user_id":"U_A","target_zone":"UNKNOWN"} | 200 回完整輸入 event，含新 utterance_id |
| GET /logs/{node} | 無 | 200 text/plain 目前日誌 |

node 枚舉：state、chat、agent、monitor、mock_speech、microphone、speaker、mock_speaker、arm_sim。action=start/stop；state 的 mode=arm_simulation/simulation/normal，API 省略為 simulation（網頁預設選 arm_simulation），其他節點不使用 mode。chat 啟動接受選填 bool `use_speaker_identity`（預設 false），report 的 mode 為 manual 或 speaker；必須停止後重啟才能切換來源。僅能停止本 admin 管理的子程序。

record 的 user_id 預設空，須先由 admin 啟動 microphone 並等到 ready；不適用 Jarvis 的連續語音。send 要求 mock_speech 與 agent/input 有訂閱者；回覆不代表模型處理完成，需以 utterance_id 比對 results。

GET /api/state 範例（nodes 只展示一項；實際包含上述全部九項）：

```json
{
  "nodes":{"state":{"name":"workbench_state","online":true,"managed":true,"exit_code":null,"mode":"simulation"}},
  "microphone":{"phase":"ready","text":""},
  "snapshot":null,
  "received":null,
  "results":[],
  "admin":"workbench_admin",
  "logs":"/home/user/.local/state/project_a/logs",
  "chat_port":8767,
  "arm_port":8768,
  "speaker":{"config":{"user_id":"","location":"","azimuth_deg":0.0},"observation":{"user_id":"","status":"unavailable"}}
}
```

snapshot 收到後為第 6 節物件；received 為帶時區 ISO 字串；results 最近 40 筆、最新在前；managed 代表程序由此管理端啟動且未退出，online 是 ROS graph 名稱存在。exit_code 尚未退出為 null；mode 對管理中的 state、chat、arm_sim 有值。

/api/speaker 的三個欄位皆必填，驗證規則同聲紋 Topic。節點停止時保存下次啟動設定；管理中的節點運行時呼叫 /mock_speaker_identity/set_parameters_atomically（rcl_interfaces/srv/SetParametersAtomically）一次更新三項，服務等待 2 秒、回覆等待 5 秒。外部啟動的節點拒絕修改。設定只存在 admin RAM；逾時後須核對觀測，不保證尚未套用。GET /api/state 的 speaker.config 是已接受設定，speaker.observation 是目前有效觀測，過期回 unavailable。

錯誤格式 `{"error":"說明"}`；一般無效操作 400、來源限制 403、不存在端點 404。沒有登入／token 驗證，僅限本機來源。

## 11. Chat HTTP：8767 全部端點

| 方法／路徑 | Request JSON／參數 | 成功 HTTP／回覆 |
| --- | --- | --- |
| GET / | 無 | 200 HTML |
| POST /api/session | {"user_id":"U_A"} | 200 {"session_id":"session-uuid"} |
| POST /api/chat | {"session_id":"session-uuid","text":"我的筆在哪裡？","think":false} | 202 {"turn_id":"turn-uuid"} |
| GET /api/state?session_id=session-uuid | query string 必填 | 200 會話快照 |
| POST /api/voice | {"session_id":"session-uuid","action":"start","think":false,"wake_name":"Jarvis","wake_threshold":0.25} | 200 {"ok":true} |
| POST /api/voice | {"session_id":"session-uuid","action":"wake"} | 200 {"ok":true} |
| POST /api/voice | {"session_id":"session-uuid","action":"stop"} | 200 {"ok":true} |

session 的 user_id 選填、≤64 字元。chat 的 text 必填 1–2000 字元；think 選填 bool，預設 false。voice start 的 wake_name 預設 Jarvis、3–40 字元、最多四個英文單字；wake_threshold 可省略以採環境設定（預設 0.25），數字 0.01–0.99。手動 wake 只允許該語音會話 waiting_wake 狀態；stop 只設定停止旗標，需輪詢到 active=false。

會話最多 32 個，滿時淘汰未忙碌且非目前語音會話者。錯誤格式 `{"error":"說明"}`；POST 參數／忙碌／不存在會話通常 400；GET 找不到會話為 404；來源限制 403；未知路徑 404。無 WebSocket／SSE，前端輪詢快照。

完整頂層快照範例：

```json
{
  "session_id":"session-uuid","model":"qwen3.5:4b","actor":"U_A",
  "busy":false,"phase":"idle","service_ready":true,
  "turns":[{"turn_id":"turn-uuid","user":"我的筆在哪裡？","content":"筆在 A1。","thinking":"","error":"","speaker_context":null,"actor":"U_A","final":"筆在 A1。"}],
  "events":[],
  "voice":{"active":false,"phase":"off","text":"","error":""}
}
```

turns 最多 20 筆、events 最多 300 筆。final 成功才加入；error 為失敗字串。content 是模型逐段累加，可能包含多次模型往返；顯示最終答案優先用 final。聲紋模式下 turns[].speaker_context 是第 4 節觀測，turns[].actor 才是當輪身分；頂層 actor 仍為建立會話的手動值。busy=false 不保證成功，須同時檢查目標 turn_id 的 error/final。

voice.phase 包含 off、other_session、loading_asr、ready、wake_ready、waiting_wake、awakened、listening、recording、recognizing、transcript、empty、processing、notice、progress_speech、speaking_final、interrupted、idle_timeout、task_finished、error（以實際事件為準）。voice 可能另有 text、error、device、model、duration_ms、keyword、spoken_text 及 diagnostics 等累積欄位；舊欄位可能保留，不應將其存在視為當前階段事件。

## 12. 內部音訊與模型協定（維護／替換模組用）

### 12.1 admin ↔ microphone

web_control=true 時，stdin 每行一個錄音請求：

```json
{"user_id":"U_A"}
```

stdout 狀態不是純 JSON，前綴固定：

```text
MIC_STATUS ["recording", ""]
MIC_STATUS ["recognizing", ""]
MIC_STATUS ["done", "我的筆在哪裡？"]
MIC_STATUS ["ready", ""]
```

節點輸出 phase=ready/recording/recognizing/done/empty；admin 另維護 offline/loading/requested。一般 stdout 混有日誌，只解析 MIC_STATUS 前綴。

### 12.2 VoiceLoop ↔ chat_audio_worker

stdin 支援以下請求（每行一筆）：

```json
{"op":"wake","enabled":true}
```

```json
{"op":"listen","timeout":15}
```

```json
{"op":"listen","wav":"/absolute/path/test.wav"}
```

wake.enabled 可設 false 關閉 KWS；listen.timeout 單位秒，worker 預設 30，VoiceLoop 通常取剩餘閒置時間與 15 秒較小值。wav 是內部測試檔案入口，不是 HTTP 上傳。沒有正式 stop JSON op，父程序管理 worker 生命週期。

stdout 事件：

| phase | 額外欄位 |
| --- | --- |
| loading_asr | 無 |
| ready | device、model |
| wake_ready、listening、recording、recognizing | 無 |
| wake | keyword |
| transcript | text、duration_ms |
| empty | 可能無額外欄位，或 text、duration_ms |
| error | error |
| telemetry | source、keyword、rms、peak、dbfs、voice_rms_threshold、wake_threshold、keyword_boost、confidence、kws_enabled、audio_frames、decode_steps、hit_count、last_hit、last_tokens |

```json
{"phase":"transcript","text":"我的筆在哪裡？","duration_ms":240}
```

telemetry 約每 0.5 秒，confidence 目前 null，不可當作聲紋置信度；last_hit 為最近喚醒 Unix 時間。VoiceLoop 把 telemetry 存成 HTTP voice.diagnostics，另加 age_seconds，不逐筆發 trace。其他狀態經 voice_event 轉成 kind=voice_階段。

VoiceLoop 的 TTS 子程序 stdin 為 `{"text":"回答","path":"Windows WAV 路徑"}`，Windows 產生 WAV 後由 WSLg paplay 播放；這是內部協定，不是 speech/command 的新版本。

### 12.3 Chat → Ollama HTTP

目前程式呼叫 `http://127.0.0.1:11434/api/chat`；以下是程式實際使用欄位，不是宣稱完整上游 API 規格。Chat 使用串流 JSON Lines；工具清單由 chat_core.TOOLS 產生。

```json
{
  "model":"qwen3.5:4b","stream":true,"think":false,
  "options":{"num_ctx":8192,"num_predict":1024,"temperature":0.3},
  "messages":[{"role":"system","content":"系統規則與當輪身分資訊"},{"role":"user","content":"我的筆在哪裡？"}],
  "tools":[{"type":"function","function":{"name":"inventory","description":"查詢工作台資料庫現況、物品或使用者。只讀。","parameters":{"type":"object","additionalProperties":false,"properties":{"action":{"type":"string","enum":["objects","users","status"]},"item":{"type":"string"},"location":{"type":"string"},"person":{"type":"string"}},"required":["action"]}}}]
}
```

上例 tools 節錄 inventory；正式第二個工具 workbench_action 使用相同四個參數，action enum=pick/place/restore/tidy/set_home/move。模型只提供這四個字串；user_id 由 Chat 注入，不由模型指定。缺少 item/location/person 時填空，參數每項最多 128 字元。

模型工具回覆與工具結果訊息：

```json
{"message":{"role":"assistant","content":"","tool_calls":[{"function":{"name":"inventory","arguments":{"action":"objects","item":"筆","location":"","person":"@me"}}}]},"done":true}
```

```json
{"role":"tool","tool_name":"inventory","content":"{\"objects\":[]}"}
```

串流也可能包含 message.content／thinking 增量；最後需 done=true，否則當作中斷。done_reason=length 當作輸出達上限錯誤。tool_name、content 目前不含 tool_call_id；trace 的 call_id 是本地計數，不是上游模型 ID。

舊 Agent 經 inventory.interpret 使用非串流 `stream:false`、`think:false` 與 JSON format schema，解碼 message.content 得到 `{"action":"objects","item":"筆","location":"","person":"@me"}`；明確句型可能完全略過模型。不是 Chat 的 tool_calls 協定，不可混用。

## 13. ROS 參數與非 JSON 標準介面

### Chat 會話身分覆寫 API

`POST http://localhost:8767/api/identity`，沿用 Chat 同源限制及 application/json：

```json
{"session_id":"existing-session-id","bypass_speaker_identity":true,"user_id":"U_A"}
```

啟用時 user_id 必須存在於 Inventory users；停用可省略 user_id。成功 200 回 `{"ok":true,"bypass_speaker_identity":true,"user_id":"U_A"}`；停用回 user_id=null。格式錯誤、未知使用者、會話忙碌或不存在回 400。Inventory 離線／逾時回 503，開關不生效。

開關只作用於指定會話；預設 false。生效後跳過 speaker_identity，使用指定手動 actor；切換來源或覆寫使用者會清除模型歷史，不重送舊任務。GET /api/state 新增 bypass_speaker_identity 與 identity_source（manual／speaker／manual_override）；turns[].identity_source 記錄提交當時來源。口述身分成功時 trace 增加 identity_resolved；因缺少身分停止工具循環時增加 identity_required。查詢工具回覆的 arm 限於 online、state、phase、held_object、active_request_id、progress、error，避免把過去故障當作當前狀態。

| 節點 | 本套件參數與預設 |
| --- | --- |
| admin | port=8765、chat_port=8767、arm_port=8768 |
| arm_sim | port=8768、accept_legacy=false；詳細 API 見 ARM_API_V1.md |
| chat | model=PROJECT_A_CHAT_MODEL 或 qwen3.5:4b、port=8767、use_speaker_identity=false |
| agent | model=PROJECT_A_MODEL 或 qwen3:4b |
| state | db_path=PROJECT_A_DB 或 /mnt/d/Robotics/project_a_ws/data/workbench.sqlite3、simulate_motion=false、arm_tracking=false；後兩者不可同時 true |
| microphone | seconds=5（1–30）、source=RDPSource、user_id=""、wav=""、web_control=false |
| mock_speaker | user_id=""、location=""、azimuth_deg=0.0 |
| speaker、monitor、mock_speech | 無額外業務參數 |

一般參數由啟動時讀取，不承諾執行時 ros2 param set 能改變應用行為；mock_speaker 每次發布讀參數，支援即時更新與格式驗證。標準 ROS parameter services 位於 /節點名/get_parameters、set_parameters、set_parameters_atomically、list_parameters、describe_parameters、get_parameter_types，使用 rcl_interfaces 的強型別，並非上述 JSON API。/parameter_events 同為 ROS 標準訊息。可用 `ros2 interface show rcl_interfaces/srv/SetParameters` 查完整型別。

## 14. 各組對接流程與驗收

| 負責端 | 最小流程 | 應核對 |
| --- | --- | --- |
| ASR 組 | 確認訂閱者 → 新 utterance_id + text 發 agent/input → 訂閱 agent/result | ID 相符、繁體文字、忙碌／錯誤；不重送新 ID 造成重複動作 |
| 聲紋／方向組 | 先用 mock_speaker → 開 Chat 聲紋模式 → 發文字 | timestamp 有效、turn.actor/context 正確、換人歷史分開；真實 source 與片段對齊待協定 |
| 資料庫組 | Inventory request → ok → 解析 result_json → 訂閱 state | 九種 action、澄清、無結果、規則衝突、模擬與一般差異 |
| 手臂組 | 優先依 ARM_API_V1.md 對接 command/control/event/state | 3D 連動已提供完整模擬閉環；實機仍需驗收與額外恢復設計。舊 arm/command 為相容介面 |
| 語音輸出組 | 訂閱 speech/command，播放 text | Jarvis 內部 TTS 不走此 Topic；避免兩套重複播報 |
| 前端組 | POST session → POST chat → 輪詢 state／turn_id | 202 是接受；busy/error/final、每輪 actor；admin 與 chat 的 API 不同埠 |
| 監控組 | transient_local 訂閱 state、訂閱 result/trace | 快照非心跳；trace 可無 turn_id；結果依 Chat／Agent 版本解析 |

Ubuntu-D 只讀查詢範例：

```bash
cd /mnt/d/Robotics/project_a_ws
source install/setup.bash
ros2 interface show workbench_interfaces/srv/Inventory
ros2 service call /project_a/workbench/inventory workbench_interfaces/srv/Inventory '{action: status}'
ros2 topic echo /project_a/agent/result
ros2 topic echo /project_a/arm/command
ros2 topic echo /project_a/workbench/state --qos-durability transient_local
```

跨程序須一致 ROS_DOMAIN_ID；chat_demo 預設 88。寫入／搬運測試用 SQLite 副本與獨立 domain；不要對正式資料直接跑本文全部動作範例。

本次為文件整理，已依 node、Inventory.srv、chat_core、chat_actions、voice worker 原始碼核對自訂端點；未重跑真實模型、硬體或跨機互通測試。未知輸入、並發、重啟去重與實體完成回報仍需各組整合驗收。

## 15. 契約原始碼

- [Inventory.srv](../src/workbench_interfaces/srv/Inventory.srv)、[state_node.py](../src/project_a_llm/project_a_llm/state_node.py)、[inventory.py](../src/project_a_llm/project_a_llm/inventory.py)
- [chat_node.py](../src/project_a_llm/project_a_llm/chat_node.py)、[chat_core.py](../src/project_a_llm/project_a_llm/chat_core.py)、[chat_actions.py](../src/project_a_llm/project_a_llm/chat_actions.py)
- [agent_node.py](../src/project_a_llm/project_a_llm/agent_node.py)、[admin_node.py](../src/project_a_llm/project_a_llm/admin_node.py)
- [mock_speaker_node.py](../src/project_a_llm/project_a_llm/mock_speaker_node.py)、[speaker_identity.py](../src/project_a_llm/project_a_llm/speaker_identity.py)
- [microphone_node.py](../src/project_a_llm/project_a_llm/microphone_node.py)、[speaker_node.py](../src/project_a_llm/project_a_llm/speaker_node.py)、[mock_speech.py](../src/project_a_llm/project_a_llm/mock_speech.py)
- [chat_voice.py](../src/project_a_llm/project_a_llm/chat_voice.py)、[chat_audio_worker.py](../src/project_a_llm/project_a_llm/chat_audio_worker.py)
