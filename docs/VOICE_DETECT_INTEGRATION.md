# 真實聲紋接入 Project A

主控台的「真實聲紋辨識（組員節點）」啟停組員的 ROS 節點 `/speaker_identity`。Windows worker 使用 WeSpeaker 比對本機聲紋 profile，Ubuntu-D 將結果送給主控台與 Jarvis。此工作區使用 [voice-detect 的 63ddeba](https://github.com/wdps100397-lang/voice-detect/commit/63ddeba)。

## 本機設定

此工作區已將組員專案放在 `D:\Robotics\voice-detect`，安裝 Windows Python 環境並建置 ROS 套件。另一台電腦可從上游取得同一版本，在 Windows 執行 `setup.cmd`，再在 Ubuntu-D 建置。

```bash
cd /mnt/d/Robotics/project_a_ws
source /opt/ros/humble/setup.bash
colcon build --base-paths src ../voice-detect/ros2 --packages-up-to project_a_llm voice_detect_node --symlink-install
source install/setup.bash
```

本機設定檔為 `D:\Robotics\voice-detect\data\project_a_live.json`。若另用新工作區，將 [設定範本](../config/voice_detect.live.json) 複製到該處。`PROJECT_A_VOICE_DETECT_DIR` 與 `PROJECT_A_VOICE_DETECT_CONFIG` 也可在啟動主控台前指定其他 WSL 絕對路徑。同一個 `ROS_DOMAIN_ID` 中使用一個聲紋發布端。

## 從主控台啟用即時辨識

1. 啟動新版主控台與「資料庫狀態」，在「聲紋辨識」按「掃描輸入裝置」，選擇 Windows WASAPI 麥克風。組員 worker 採用獨佔收音，Jarvis 須使用另一個輸入裝置。
2. 為要使用的 profile 選擇工作台使用者。若 profile ID 本身與 `users.user_id` 完全相同，系統可直接採用。其餘 profile 需要明確對應，例如將 profile 名稱對應至 `U_A`。主控台從 SQLite 快照取得下拉選單，已有的 profile 不用重新註冊或更名。

   小安 `U_A`、小林 `U_B`、小陳 `U_C` 分別對應 A、B、C 收納區。要用聲紋切換到 `U_C`，可在同一選單把第三位使用者的 profile 對應到該 ID。
3. 調整相似度門檻、最低分差、音窗、更新間隔與取樣率，按「儲存並套用設定」。設定寫入 `data/project_a_live.json`。由主控台管理且正在運行的聲紋節點會重新啟動並重讀設定。
4. 在「Jarvis 身分來源」選「即時聲紋辨識」並套用。主控台會啟動真實聲紋節點（若尚未啟動），並切換目前由主控台管理的 Jarvis，下一輪生效。若 Jarvis 已停止，所選模式會在下次從主控台啟動時生效。測試用的「略過聲紋」如果正在使用，請在該對話會話內關閉。
5. 啟用 Jarvis 連續語音，使用已註冊的講者說出完整指令。主控台顯示辨識到的 profile、對應帳號、相似度與分差。Jarvis 每輪的 `speaker_context` 同時保留 `profile_id` 與實際使用的 `user_id`。

「即時聲紋辨識」只採用真實聲紋 Topic。未知、過期或無法對應工作台 ID 時，該輪不採用身分。部署範本停用方位。即時模式所需有效語音為音窗的 80%，上限 2 秒。預設音窗 1.5 秒，需要至少 1.2 秒有效語音。新版在 `pending` 時表示仍在累積，`insufficient_speech` 時表示有效語音不足，`held` 表示上一段發話已結束。主控台會顯示上一筆有效分數及時間。更新到新版程式後，需重新啟動原控制室才會載入新版節點和設定。

## 首次註冊或補錄

1. 在 Windows 開啟 PowerShell 並進入 `D:\Robotics\voice-detect`。以 `.\voice.cmd devices` 查詢預計使用的 WASAPI 輸入編號，填入 `data/project_a_live.json` 的 `devices`，例如 `[28]`。編號以實際裝置清單為準。
2. 執行 `.\voice.cmd ui` 開啟註冊頁，選擇 `data/speakers.json`，以工作台資料庫的 ID（例如 `U_A`）註冊至少兩段不同的錄音。每段至少要有 2 秒有效語音。已有 profile 時可將其放在該路徑，並核對模型版本及使用者 ID。聲紋檔與錄音保存在本機 `voice-detect/data` 和 `voice-detect/runs`。
3. 關閉註冊工具的錄音，回主控台重新讀取設定。若模擬聲紋正在執行，先停止它，再套用即時辨識。

沒有 profile 時，主控台可顯示註冊提示，該輪不會取得真實 ID。完成註冊或修改音訊裝置後，重新啟動真實聲紋節點即可載入。要先測搬運，可在 Jarvis 對話頁套用「略過聲紋身分檢查（測試）」。

## ROS 資料與時間配對

三個 Topic 使用 `std_msgs/msg/String` 的 JSON，QoS reliable、volatile、depth 10。新版 `identity` 即使無方位也會發布，`azimuth_deg` 為 null。Jarvis 優先採用較新或同時間的 `identity` 判定講者。空 ID 會清除當前講者。`recognition` 提供各 profile 分數、辨識狀態及舊版相容身分，`direction` 提供該音窗的方向診斷。模擬來源依原有 `identity` 契約。

```json
{"status":"recognized","user_id":"U_A","timestamp":1795478400.0,"source":"voice_detect"}
```

上例是 `/project_a/speaker/recognition`。這裡的 `user_id` 是組員節點註冊的 profile ID。Jarvis 以 `project_a_profile_map` 對應到工作台 ID，再向 Inventory 確認使用者已登記。文字提交與主控台使用最近 3 秒內的觀測，連續語音則近似配對到當輪發話結束時間前 1.5 秒至後 0.3 秒內最新的真實觀測，避免語音轉文字耗時造成過期。真人同時發話、短句或背景聲需要現場驗收。

相關文件：[聲紋 API](NODE_API_CONTRACTS.md#4-聲紋方向speakeridentity)、[主控台指南](CONSOLE_USER_GUIDE.md)、[現行節點圖](NODE_ARCHITECTURE.md)。

## 驗證方式

```bash
python3 src/project_a_llm/test/voice_detect_live_smoke.py
```

本次已在 Ubuntu-D 建置兩個套件，並用 Windows WeSpeaker 載入提供的四筆 profile，確認各為與模型相符的 256 維向量。隔離測試確認主控台能儲存門檻與對應，在 Jarvis 執行中切到即時來源。測試 worker 送出無方位的辨識結果，經組員 ROS 節點發布，Jarvis 對應為 `U_A` 後完成模擬搬運並寫入 SQLite 副本。真人辨識與雙路收音待選好裝置、確認使用者對應後驗收。
