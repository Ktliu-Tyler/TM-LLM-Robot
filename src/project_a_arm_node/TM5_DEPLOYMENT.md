# TM5 電腦部署與驗收

這份部署包安裝在 **連接 TM5 的 Ubuntu 電腦**。使用 ROS 2 Humble、colcon、`rclpy` 與 `std_msgs`。主控端第一輪只需要 Windows 瀏覽器或 Python 3。

- **DryRun** 能立即跑通兩台電腦之間的 `pick` / `place` / `handover` / `store` / `home`、`stop`（暫停）／`resume`／`abort`（放棄放回）、SQLite `home_location` 同步與事件回報，手臂保持靜止。
- **實機模式** 需要組員的 TM5 執行節點或 `ArmHardwareDriver` 實作（**完整對接步驟、Python 骨架與 JSON 範例請直接看 [組員實機對接交接文件](TEAMMATE_HANDOFF.md)**）。此包提供 v1 執行框架、SQLite 庫存同步與區網閘道。

## 1. 複製並建置

將 `project_a_arm_node_tm5.zip` 傳到 TM5 電腦的家目錄，可使用 USB 或既有 SSH。也可直接把 `project_a_arm_node` 資料夾放到下面 workspace 的 `src`。

```bash
mkdir -p ~/project_a_tm5_ws/src
cd ~/project_a_tm5_ws
unzip ~/project_a_arm_node_tm5.zip -d src
source /opt/ros/humble/setup.bash
colcon build --base-paths src --symlink-install --packages-select project_a_arm_node
source install/setup.bash
ros2 pkg executables project_a_arm_node
```

應列出 `robot_node`、`lan_gateway`、`lan_client`、`remote_cli`。之後每個新終端先載入 Humble 和此 workspace 的 `install/setup.bash`。

## 2. 雙機 DryRun

1. 在 TM5 電腦用 `ip -4 -brief address` 找與主控電腦同網段的 IPv4。以下以 `192.168.1.50` 為例。
2. 讓主控電腦能連入該 IP 的 TCP `8769`。若已啟用 UFW，將 `<MAIN_PC_IP>` 換成主控電腦的實際 IPv4，可用 `sudo ufw allow from <MAIN_PC_IP> to any port 8769 proto tcp` 放行。HTTP 與 Token 請在可信實驗室區網內使用。
3. 在 TM5 電腦同一個終端啟動 DryRun。將 `ARM_LAN_HOST` 換成步驟 1 的 IP，Token 請使用自訂字串，例如以 `arm-` 開頭的英數字串。

```bash
cd ~/project_a_tm5_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
ARM_LAN_HOST=192.168.1.50
read -rsp 'Arm Token: ' ARM_TOKEN; printf '\n'
ros2 run project_a_arm_node robot_node --ros-args \
  -p driver_class:=dry_run -p lan_host:="$ARM_LAN_HOST" \
  -p lan_port:=8769 -p auth_token:="$ARM_TOKEN"
```

主控 Windows 瀏覽器開啟 `http://192.168.1.50:8769/`，輸入 Token 並按「連線／套用 Token」。確認畫面顯示 `robot_node:dry_run`、`ONLINE`、`IDLE`。保留預設的 `P01`、來源 `A1`、目標 `Workbrench`，按 **HANDOVER**。右側應依序出現 `accepted`、`pick_completed`、`place_completed`、`task_completed`，最後回到 `IDLE`。終態應為 `outcome: "SUCCEEDED"`、`simulated: true`、`physical_completion: false`。

若使用 Windows CLI，將下方 `PYTHONPATH` 改成主控端的套件資料夾，並填入實際 IP、Token。

```powershell
$env:PYTHONPATH = 'D:\Robotics\project_a_ws\src\project_a_arm_node'
$env:PROJECT_A_ARM_URL = 'http://192.168.1.50:8769'
$env:PROJECT_A_ARM_TOKEN = '<與 TM5 電腦相同的 Token>'
python -m project_a_arm_node.remote_cli health
python -m project_a_arm_node.remote_cli handover --object P01 --source A1 --target Workbrench
```

CLI 和網頁各自都可完成測試。若先在網頁搬過同一物品，第二次測試請將來源改為它目前所在的位置。結束用 Ctrl+C 停止 DryRun。

## 3. 接組員提供的 TM5 執行端

### 組員已有獨立 ROS 2 v1 節點

1. 在 TM5 電腦啟動組員的 TM5 驅動和 v1 執行節點。依組員 workspace 的方式載入 ROS 環境。
2. 在第二個終端啟動 `lan_gateway`。套用與組員節點相同的 `ROS_DOMAIN_ID` 和相容的 DDS 設定。若域設為預設值且組員未另行設定，可維持預設。DryRun 的 `robot_node` 此時應已停止。

```bash
cd ~/project_a_tm5_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
ARM_LAN_HOST=192.168.1.50
read -rsp 'Arm Token: ' ARM_TOKEN; printf '\n'
ros2 run project_a_arm_node lan_gateway --ros-args \
  -p lan_host:="$ARM_LAN_HOST" -p lan_port:=8769 -p auth_token:="$ARM_TOKEN"
```

組員執行節點的四個 Topic 都使用 `std_msgs/msg/String`，內容為 Arm API v1 JSON。

| Topic（前綴 `/project_a/arm/v1`） | 組員節點 | QoS |
| --- | --- | --- |
| `/command`、`/control` | 訂閱 | Reliable、Volatile、depth 10 |
| `/event` | 發布 | Reliable、Volatile、depth 100 |
| `/state` | 發布心跳 | Reliable、Transient Local、depth 1 |

`state` 持續發布，建議 10 Hz。閘道超過 3 秒未見心跳會顯示 OFFLINE。先用 `ros2 topic info /project_a/arm/v1/command --verbose` 確認只有一個執行端訂閱，用 `ros2 topic echo /project_a/arm/v1/state --qos-durability transient_local --once` 確認有狀態，再用主控端的 `health` 確認跨機可見。HTTP `202 dispatched` 表示閘道已送出請求，需按同一個 `request_id` 等執行端事件。實機成功回執應有 `simulated: false` 與 `physical_completion: true`。

### 組員提供 Python 硬體驅動類別

載入包含該 Python 類別的 workspace 後，啟用 `robot_node` 並以 `-p driver_class:=套件.模組:類別` 指定組員的 `ArmHardwareDriver` 實作。沿用 DryRun 指令的 IP、埠和 Token，確認連線模式顯示 `robot_node:hardware`。這個模式使用內建閘道，埠 `8769` 由 `robot_node` 單獨使用。

上機前由現場組員核對工作區、位置校正、夾爪與回授，先驗證控制器的實體急停。網頁的 ESTOP 是使用 v1 協定的軟體停止。

## 4. 選用主控 ROS 2 橋接

單用網頁或 CLI 驗收無需此步驟。若主控端需要收發本機的 v1 Topic，在 Ubuntu-D 的 Project A workspace 先依第 1 節建置套件，再執行：

```bash
cd /mnt/d/Robotics/project_a_ws
source /opt/ros/humble/setup.bash
source install/setup.bash
read -rsp 'Arm Token: ' ARM_TOKEN; printf '\n'
ros2 run project_a_arm_node lan_client --ros-args \
  -p remote_url:=http://192.168.1.50:8769 -p auth_token:="$ARM_TOKEN"
```

另一終端載入相同環境並執行 `ros2 topic echo /project_a/arm/v1/event`。主控 ROS domain 內只保留一個 v1 手臂提供者。`lan_client` 會自動將主機 `/project_a/workbench/state`（含使用者動態修改的 `home_location`）推播至 TM5 端 `/api/arm/v1/inventory`，並將實機與 DryRun 回執寫回主機 SQLite。

## 排錯與驗收順序

| 狀況 | 檢查 |
| --- | --- |
| 瀏覽器無法開啟 | Windows 執行 `Test-NetConnection 192.168.1.50 -Port 8769`。檢查選用的區網 IP、Ubuntu 防火牆和服務啟動終端。 |
| API 回 `401` | 確認兩邊 Token 一致，網頁重新按「連線／套用 Token」。 |
| 網頁能開但顯示 OFFLINE | 檢查執行器是否啟動、ROS domain、四個 Topic 和 `state` 的 QoS 與心跳。 |
| 出現 `STALE_REQUEST` | 同步兩台電腦時鐘，尤其是經主控端 ROS Topic 派送時。 |
| 結果停在 `202 dispatched` | 查看相同 `request_id` 的事件、ROS 執行端日誌和實際狀態，再決定是否重新發送。 |

驗收依序為 **Windows → TM5 電腦 DryRun**、**主控 ROS → 橋接 → TM5 電腦 DryRun／組員執行端**、**現場受控實機測試**。
