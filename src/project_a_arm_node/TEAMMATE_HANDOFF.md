# Project A 機器人手臂跨機節點 — 組員實機對接交接文件

本文件提供給負責 **Techman TM5 機械手臂 ＋ 視覺相機** 的組員。
跨機通訊、狀態機、網頁測試面板與主機 SQLite 資料庫同步皆已在 `project_a_arm_node` 完成並通過雙機模擬測試，你只需要把**相機辨識**與 **TM5 運動／夾爪控制**接進既有介面即可完成整套系統聯調。

---

## 1. 已完成項目與職責分工

| 模組 | 狀態 | 負責端與說明 |
| :--- | :---: | :--- |
| **區網 HTTP + SSE 閘道與測試面板 (`:8769`)** | 已完成 | `robot_node` / `lan_gateway` 內建，瀏覽器直接開啟即可跨機測試所有指令與觀看即時事件流 |
| **主機 SQLite 即時雙向同步 (`lan_client` + `arm_tracking`)** | 已完成 | 使用者在主控台下令修改預設位置（例如「把立可帶預設位置改為 B3」）會即時推播至手臂端；手臂回報里程碑後主機自動更新 SQLite，確保帳實一致 |
| **分區防呆、`store` 排程與 `stop/resume/abort` 狀態機** | 已完成 | `ArmExecutor` 已實作所有區域檢查、`store` 查表歸位迴圈、暫停續跑與放棄安全放回邏輯 |
| **TM5 運動軌跡、夾爪 I/O 與相機視覺辨識** | **待組員接入** | 確認格位物品是否存在、掃描工作區物品清單、各點位運動與夾爪開合確認 |

---

## 2. 位置 ID 與現行 Contract 指令總覽

### 2.1 標準位置 ID（區分大小寫）
* **取物／歸位收納格（共 8 格，每格上限 1 件）**：`A1`, `A2`, `A3`, `A4`, `B1`, `B2`, `B3`, `B4`
* **工作區（回收區，可放多件）**：`Workbrench` *(注意拼字含 r，與全系統資料庫一致)*
* **左右交付區（可放多件）**：`Place_L`, `Place_R`
* **預設示範物品**：`P01`（筆，預設 `A1`）、`E01`（橡皮擦，預設 `A4`）、`CT01`（立可帶，預設 `B1`）、`LEAD01`（筆芯盒，預設 `B2`）

### 2.2 動作指令（`/project_a/arm/v1/command`）

| `command` | 必填欄位 | 選填欄位 | 區域限制與實機行為要求 |
| :--- | :--- | :--- | :--- |
| **`pick`** | `object_id`, `source_location` | `timeout_sec`, `user_id` | **限定取物區 `A1–A4, B1–B4`**。手臂端須先用相機確認該格是否有 `object_id`：<br>• **有找到**：回傳 `object_found` 並進行夾取，抬起後回傳 `pick_completed`（SQLite 更新為 `GRIPPER`）。<br>• **不存在**：回傳失敗 `OBJECT_NOT_FOUND`（手臂保持 `IDLE` 不鎖死，SQLite 自動將該物標為 `UNKNOWN` 並回報 LLM）。<br>• **放錯物品**：回傳 `WRONG_OBJECT_IN_SLOT`。 |
| **`place`** | `object_id`, `target_location` | `timeout_sec`, `user_id` | **限定放置區 `Workbrench, Place_L, Place_R`**。夾爪須持有 `object_id`，放下並確認後回傳 `place_completed(verified=true)`（SQLite 更新為 `target_location`）。 |
| **`handover`** | `object_id`, `source_location`, `target_location` | `timeout_sec`, `user_id` | **`pick` + `place` 組合機制**（來源限 `A1–B4`，目標限 `Workbrench / Place_L / Place_R`）。 |
| **`store`** | *(無)* | `object_ids`, `timeout_sec`, `user_id` | **工作區回收歸位**：<br>1. 先用相機掃描 `Workbrench`，發出 `workspace_scanned`（若**為空** `is_empty: true` 或有**不認識的物品** `unknown_objects` 皆須回傳）。<br>2. 向同步自 SQLite 的庫存表查詢已知物品當前的 `home_location`（支援 `object_ids` 指定單／多件，不填代表工作區全部已知物品）。<br>3. 逐一將已知物品從 `Workbrench` 放回各自的 `home_location`（`A1–B4`），每件皆發 `pick_completed` 與 `place_completed` 即時更新 SQLite；未登記異物留在 `Workbrench` 不夾取並於 `store_result` 回報 LLM。 |
| **`home`** | *(無)* | `timeout_sec` | 空夾爪狀態下回到安全待命點。 |

### 2.3 控制指令（`/project_a/arm/v1/control`）

| `command` | 額外欄位 | 行為要求 |
| :--- | :--- | :--- |
| **`stop`** | *(無)* | **緊急暫停**：立即暫停目前運動並進入 `PAUSED` 狀態，**夾爪維持原狀絕不鬆開**，保留目前進度與資料庫狀態。 |
| **`resume`** | *(無)* | **暫停後續跑**：從 `PAUSED` 恢復繼續完成當前任務。 |
| **`abort`** | *(無)* | **放棄並安全放回**：放棄目前暫停（或執行中）的任務；若夾爪正持有物品，自動將物品安全放回原儲位（或 `Workbrench`）並發 `place_completed` 更新 SQLite，最後回到 `HOME` 待命點（終態 `outcome: "ABORTED"`）。 |
| **`reset_fault`** | *(無)* | 排除硬體／相機故障（`FAULT`）後解鎖回 `IDLE`。 |
| **`emergency_stop` / `reset_stop`** | *(無)* | 硬體級軟體急停鎖定（`ESTOP`，立即終止任務不自動移動）與解除鎖定。 |

---

## 3. 先在 TM5 電腦跑通 DryRun 測試節點（3 分鐘驗證）

`project_a_arm_node` 只依賴 ROS 2 Humble 內建的 `rclpy` 與 `std_msgs`，不需安裝 LLM 或語音套件：

```bash
mkdir -p ~/project_a_tm5_ws/src
# 將 project_a_arm_node 資料夾複製到 ~/project_a_tm5_ws/src/
cd ~/project_a_tm5_ws
source /opt/ros/humble/setup.bash
colcon build --base-paths src --symlink-install --packages-select project_a_arm_node
source install/setup.bash

# 啟動內建 DryRun 跨機測試節點（開啟 0.0.0.0:8769 網頁測試台與 API）
ros2 run project_a_arm_node robot_node --ros-args \
  -p driver_class:=dry_run \
  -p lan_host:=0.0.0.0 \
  -p lan_port:=8769
```

啟動後，在同一區網任一台電腦瀏覽器打開 `http://<TM5電腦IP>:8769/`，即可直接點擊測試：
* `HANDOVER` / `PICK` / `PLACE` / `STORE` / `HOME`
* 搬運途中按 `STOP 緊急暫停` → 再按 `RESUME 繼續執行` 或 `ABORT 放棄並放回`
* 在面板「DryRun 相機／故障情境模擬」切換 `OBJECT_NOT_FOUND` 或 `STORE 桌面出現未登記異物` 觀察事件回傳格式。

---

## 4. 實機對接方式（二選一，強烈推薦方式 A）

### 方式 A（推薦，最省工）：繼承 `ArmHardwareDriver`

使用此方式時，**所有 JSON 檢查、分區防呆、`store` 查 SQLite `home_location` 迴圈、`stop` 暫停等待與 `abort` 自動放回排程，都已經由 `ArmExecutor` 寫好了**！
你只需要新增一個 Python 類別繼承 `project_a_arm_node.driver_base.ArmHardwareDriver`，實作相機與 TM5 動作函式：

```python
from project_a_arm_node.driver_base import ArmDriverError, ArmHardwareDriver


class Tm5RealDriver(ArmHardwareDriver):
    is_physical = True

    def __init__(self):
        # TODO: 初始化你的 TM5 ROS client / socket 與相機介面
        self._tcp = [0.0, 0.28, 0.42]

    def current_tcp_m(self):
        # 回傳目前 TCP 座標 [x, y, z] (公尺)
        return list(self._tcp)

    # ---- 1. 相機視覺介面 ----
    def verify_source(self, object_id, source_location, ctx):
        """pick / handover / store 夾取前確認物品是否存在於 source_location。"""
        ctx.check()  # 若處於 stop 暫停會在此安全等待；若被 abort 會自動拋出中斷
        # TODO: 移動到拍照位並用相機辨識 source_location
        # 若相機連線失敗：
        #   raise ArmDriverError("CAMERA_TIMEOUT", "Camera frame timeout")
        # 若格位內無此物品：
        #   raise ArmDriverError("OBJECT_NOT_FOUND", f"{object_id} not in {source_location}")
        # 若格位內是別的物品：
        #   raise ArmDriverError("WRONG_OBJECT_IN_SLOT", "Wrong item", observed_object_id="E01")
        return {
            "method": "tm5_camera",
            "confidence": 0.98,
            "frame_id": "workbench",
            "position_m": [0.0, 0.0, 0.04],  # 可放相機算出的 3D 抓取點供後續 step 使用
        }

    def scan_workspace(self, location, known_object_ids, ctx):
        """store 指令第一步：用相機掃描工作區 (Workbrench) 有哪些物品。"""
        ctx.check()
        # known_object_ids 為目前 SQLite 內所有已註冊 ID，例如 ['P01', 'E01', 'CT01', 'LEAD01']
        # TODO: 用相機拍攝 Workbrench：
        # - 辨識出屬於 known_object_ids 的物品放入 recognized_objects
        # - 畫面上有其他不認識的異物放入 unknown_objects
        # - 若桌面全空，兩個 list 都回傳 []
        return {
            "recognized_objects": [],  # 例如 ["P01", "CT01"]
            "unknown_objects": [],     # 例如 [{"label": "unknown_cup", "position_m": [0.05, -0.2, 0.04]}]
            "evidence": {"method": "tm5_camera", "location": location},
        }

    # ---- 2. TM5 取放與回待命點動作 ----
    # 每個長動作中間請呼叫 ctx.check() 或 ctx.sleep(dt) 以支援 stop 暫停與 abort 中斷
    def approach_source(self, object_id, source_location, evidence, ctx):
        ctx.check()
        # TODO: 移動到 source_location 上方安全高度

    def descend_pick(self, object_id, source_location, evidence, ctx):
        ctx.check()
        # TODO: 下降至夾取點

    def grasp(self, object_id, source_location, ctx):
        ctx.check()
        # TODO: 閉合夾爪

    def verify_grasp(self, object_id, source_location, ctx):
        ctx.check()
        # TODO: 確認夾爪有夾到物品，若空夾則 raise ArmDriverError("GRASP_FAILED", "Gripper missed")

    def lift(self, object_id, source_location, ctx):
        ctx.check()
        # TODO: 抬起至安全高度（此步完成後系統會自動發送 pick_completed 更新 SQLite 為 GRIPPER）

    def move_to_target(self, object_id, target_location, ctx):
        ctx.check()
        # TODO: 移動到 target_location 上方（注意：store 與 abort 時 target_location 會是 A1-B4 原格）

    def descend_place(self, object_id, target_location, ctx):
        ctx.check()
        # TODO: 下降至放置高度

    def release(self, object_id, target_location, ctx):
        ctx.check()
        # TODO: 張開夾爪釋放物品

    def verify_place(self, object_id, target_location, ctx):
        ctx.check()
        # TODO: 確認物品已穩定放置（此步完成後系統自動發送 place_completed 更新 SQLite 位置）

    def retreat(self, object_id, target_location, ctx):
        ctx.check()
        # TODO: 退回 target_location 上方安全高度

    def home(self, ctx):
        ctx.check()
        # TODO: 回到安全待命姿態 HOME

    # ---- 3. 即時暫停／恢復硬體 Hook ----
    def on_stop(self):
        # TODO: 收到 `stop` 時立即呼叫（例如透過 TM5 Listen Node / I/O 暫停當前運動，夾爪保持原狀！）
        pass

    def on_resume(self):
        # TODO: 收到 `resume` 時恢復運動
        pass

    def on_abort(self, request_id):
        # TODO: 收到 `abort` 時停止原任務殘餘軌跡，隨後 ArmExecutor 會自動呼叫上方 place/home 完成安全放回
        pass

    def on_emergency_stop(self):
        # TODO: 硬體急停鎖定
        pass
```

掛載你的 Driver 啟動實機節點：
```bash
ros2 run project_a_arm_node robot_node --ros-args \
  -p driver_class:=your_package.tm5_driver:Tm5RealDriver \
  -p lan_host:=0.0.0.0 \
  -p lan_port:=8769
```

---

### 方式 B：使用組員自訂的獨立 ROS 2 節點 ＋ `lan_gateway`

若你希望維持獨立的 ROS 2 Node，請在 TM5 電腦啟動你的節點並搭配 `lan_gateway`：

```bash
# 終端 1：你的 TM5 ROS 2 節點
ros2 run <your_pkg> <your_arm_node>

# 終端 2：跨機閘道（自動提供 :8769 API 與 SQLite 庫存同步）
ros2 run project_a_arm_node lan_gateway --ros-args -p lan_host:=0.0.0.0 -p lan_port:=8769
```

你的節點須對接以下 ROS 2 Topic（皆為 `std_msgs/msg/String` UTF-8 JSON）：

1. **訂閱 `/project_a/arm/v1/command`**（接收 `pick`, `place`, `handover`, `store`, `home`）
2. **訂閱 `/project_a/arm/v1/control`**（接收 `stop`, `resume`, `abort`, `reset_fault`, `emergency_stop`, `reset_stop`, `cancel`）
3. **訂閱 `/project_a/workbench/state`**（QoS `TRANSIENT_LOCAL`，或呼叫 `GET http://127.0.0.1:8769/api/arm/v1/inventory`）：
   * 取得主機 SQLite 即時同步之物品清單與最新 `home_location`：
     ```json
     {
       "objects": [
         {"object_id": "P01", "name": "筆", "owner": "U_A", "location": "Workbrench", "home_location": "A1"},
         {"object_id": "CT01", "name": "立可帶", "owner": "U_B", "location": "Workbrench", "home_location": "B3"}
       ]
     }
     ```
4. **發布 `/project_a/arm/v1/state`**（10 Hz 心跳，QoS `TRANSIENT_LOCAL`, `depth=1`）：
   * `state` 為 `"IDLE"` / `"BUSY"` / `"PAUSED"` / `"FAULT"` / `"ESTOP"`，`simulated: false`。
5. **發布 `/project_a/arm/v1/event`**（QoS `VOLATILE`, `depth=100`）：
   * 實機完成任務時請帶 `"simulated": false` 與 `"physical_completion": true`。
   * **`store` 必發事件順序**：
     1. `accepted`
     2. `workspace_scanned`：`{"location": "Workbrench", "is_empty": false, "recognized_objects": ["CT01"], "unknown_objects": []}`
     3. 每件歸位依序發：`object_found` → `pick_completed` → `place_completed` (`"verified": true, "target_location": "B3"`)
     4. `task_completed`：
        ```json
        {
          "schema_version": "1.0",
          "boot_id": "<your_boot_uuid>",
          "seq": 12,
          "timestamp": 1796700000.0,
          "simulated": false,
          "request_id": "<same_request_id>",
          "event": "task_completed",
          "state": "IDLE",
          "phase": "IDLE",
          "command": "store",
          "outcome": "SUCCEEDED",
          "held_object": null,
          "physical_completion": true,
          "store_result": {
            "location": "Workbrench",
            "is_empty": false,
            "recognized_objects": ["CT01"],
            "stored_objects": [{"object_id": "CT01", "source_location": "Workbrench", "target_location": "B3"}],
            "skipped_objects": [],
            "unknown_objects": []
          },
          "terminal": true
        }
        ```

---

## 5. 主控電腦與 TM5 電腦雙機聯調啟動步驟

1. **TM5 電腦**啟動 `robot_node`（或組員節點 + `lan_gateway`），確認區網 IP（例如 `192.168.1.50:8769`）。可先於瀏覽器開啟 `http://192.168.1.50:8769` 進行單節點獨立測試。
2. **主控電腦（Ubuntu-D）**啟動主控台（預設**關閉**機械手臂串聯，不會在啟動時誤觸手臂）：
   ```bash
   cd /mnt/d/Robotics/project_a_ws
   source /opt/ros/humble/setup.bash
   source install/setup.bash
   python3 scripts/chat_demo.py
   ```
   開啟主控台 `http://localhost:8765`，找到 **「機械手臂串聯與跨機控制」** 區塊：
   - 串聯目標選 **「跨機機械手臂節點（HTTP+SSE 區網橋接）」**，填入 `http://192.168.1.50:8769`（及選用 `X-Arm-Token`）。
   - 先按 **「🔍 測試單節點連線」**，確認顯示 `單節點連線正常`、`executor_online=true`、`狀態=IDLE`。
   - 確認無誤後，按 **「⚡ 開啟機械手臂串聯」**：主控台會自動啟動 `workbench_arm_lan_client`、將 `workbench_state` 切換至手臂回執追蹤模式，並即時開啟 Jarvis 連續對話的手臂呼叫權限（無須另外手開終端執行 `lan_client`）。
   - *(備用純命令列啟動：`ros2 run project_a_arm_node lan_client --ros-args -p remote_url:=http://192.168.1.50:8769`)*
3. **驗收檢查表**：
   - [ ] **相機確認有物取放**：對 Jarvis 說「我是員工A，幫我拿我的筆」→ 相機確認 `A1` 有 `P01`（回報 `object_found`）→ 夾到 `Workbrench` → 主控台 SQLite 顯示 `P01` 在 `Workbrench`。
   - [ ] **相機確認無物防偏差**：手動把 `A4` 橡皮擦拿走，對 Jarvis 說「幫我拿橡皮擦」→ 相機回報 `OBJECT_NOT_FOUND` → 手臂維持 `IDLE`、主控台 SQLite 自動將 `E01` 更新為 `UNKNOWN` 並由語音誠實告知。
   - [ ] **動態修改預設儲位 + `store` 歸位**：對 Jarvis 說「把筆的預設位置改為 A3」→ 網頁測試台 `8769` 庫存表立即顯示 `P01` 的 `home` 變為 `A3` → 接著說「清理桌面」→ 手臂相機掃描 `Workbrench` 並將 `P01` 放回 **`A3`**，SQLite 更新為 `A3`。
   - [ ] **`store` 空桌面與未知異物**：`Workbrench` 全空時說「清理桌面」→ 回報桌面為空；放一個水杯在 `Workbrench` 說「清理桌面」→ 回報偵測到未登記物品並保留在桌上。
   - [ ] **`stop` 暫停續跑與放棄放回**：搬運途中在 `:8769` 按 `STOP` → 手臂暫停且不掉物（`PAUSED`）→ 按 `RESUME` 可完成搬運；若按 `ABORT` 則自動把夾持物放回原位並回到 `HOME` 待命點，SQLite 位置完全一致。
