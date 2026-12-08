# 獨立聲紋／方向模擬節點

組員的真實聲紋發布端已可由主控台啟停，請參閱 [真實聲紋整合](VOICE_DETECT_INTEGRATION.md)。下文說明模擬發布端。

目前是模擬辨識結果，不錄音、不執行聲紋模型或聲源定位。ASR 仍獨立產生文字；日後音訊接收與辨識可替換此發布端。這不是身分驗證機制。

連續對話可用「略過聲紋身分檢查（測試）」開關暫時改用指定手動使用者；作用於單一會話，下輪生效，不改 mock_speaker 的發布。開關預設關閉，切換清除模型歷史。操作見 [主控台指南](CONSOLE_USER_GUIDE.md)，HTTP `/api/identity` 規格見 [API 文件](NODE_API_CONTRACTS.md)。

```text
mock_speaker → /project_a/speaker/identity ─┐
ASR／連續對話文字 ────────────────────────┴→ workbench_chat → 模型／Inventory
```

固定輸出 Topic：`/project_a/speaker/identity`，型別 `std_msgs/msg/String`（JSON），每 0.5 秒發布一次，volatile、reliable、depth 10。所有使用者共用此 Topic。節點名稱為 `/mock_speaker_identity`。

```json
{"user_id":"U_A","location":"front","azimuth_deg":30.0,"timestamp":1795392000.0,"source":"mock"}
```

- `user_id`：對應工作台 users 的 ID。示範帳號為 `U_A`、`U_B`，分屬 A／B 區。空字串或 `UNKNOWN` 代表未知。預設空字串。
- `location`：模擬位置標籤，預設空字串，代表未提供；不是物品的資料庫儲位。
- `azimuth_deg`：相對麥克風的水平角，正前方 0°、左側正值、右側負值，範圍 [-180, 180]。預設 0°；沒有距離或世界座標。
- `timestamp`：發布時的 Unix 秒數。對話端只接受距當下 0–3 秒的觀測；跨主機需要時鐘同步。
- `source`：此原型僅接受 `mock`，真實辨識器接入時須擴充驗證及測試。

## 啟動與切換使用者

Ubuntu-D 的各終端先執行：

```bash
cd /mnt/d/Robotics/project_a_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
# 與其他節點使用相同 ROS_DOMAIN_ID；chat_demo 預設為 88。
```

啟動模擬發布端：

```bash
ros2 run project_a_llm mock_speaker --ros-args -p user_id:=U_A -p azimuth_deg:=30.0 -p location:=front
```

另一終端可查看／變更模擬值：

```bash
ros2 topic echo /project_a/speaker/identity
ros2 param set /mock_speaker_identity user_id U_B
ros2 param set /mock_speaker_identity azimuth_deg -45.0
ros2 param set /mock_speaker_identity location right
ros2 param set /mock_speaker_identity user_id UNKNOWN
```

各參數設定獨立生效；需要同時切換完整情境時，停止發布端並帶齊參數重新啟動。

啟動對話端（先停止已運行的 chat，避免重複處理與埠衝突）：

```bash
ros2 run project_a_llm chat --ros-args -p speaker_source:=mock
```

`speaker_source` 預設為 `manual`，設定 `mock` 時只採用模擬聲紋。管理頁可切換其管理中的 Jarvis，下一輪生效，也可在啟動前設定來源。既有 `use_speaker_identity=true` 等同 `auto`。模擬聲紋可由節點管理啟停，並在聲紋區一次套用 ID、位置與角度。詳見 [主控台操作指南](CONSOLE_USER_GUIDE.md)。使用模擬來源時，HTTP 文字、Jarvis 語音與 agent/input 會使用符合時效的模擬觀測。方向與位置一起送進模型系統情境，但不作為手臂座標。每輪監控資料的 `actor`、`speaker_context` 可核對實際使用值；會話外層 actor 仍是建立會話時的手動值。

同一會話按 user ID 分開模型歷史（最多 32 位，每位 10 輪）；未知／過期身分不讀寫個人歷史、不退回手動身分，既有工具限制會阻止需身分的動作。監控頁仍保留各輪紀錄，並非存取權隔離。

文字提交採最新有效觀測。真實聲紋與連續語音另依發話時間在觀測緩衝區配對，詳見 [真實聲紋整合](VOICE_DETECT_INTEGRATION.md)。現場多人重疊發話仍待驗收。

## 驗證

```bash
colcon build --base-paths src --symlink-install --packages-select workbench_interfaces project_a_arm_node project_a_llm
source install/setup.bash
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider src/project_a_llm/test/test_speaker_identity.py src/project_a_llm/test/test_chat_core.py -q
ROS_DOMAIN_ID=91 PYTHONDONTWRITEBYTECODE=1 python3 src/project_a_llm/test/speaker_identity_live_smoke.py
```

Domain 91 須未被其他測試占用。Smoke test 啟動已安裝的 mock_speaker 入口與真實 ROS 訂閱，以確定性模型驗證情境與歷史隔離，不呼叫真實模型、不寫資料庫。
