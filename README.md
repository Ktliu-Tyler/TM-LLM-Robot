# TM-LLM-Robot

以 ROS 2 Humble、Qwen 與 SQLite 實作的智慧工作台助理。Jarvis 可透過文字或連續語音查詢物品、安排搬運，並等待 3D 手臂與 SQLite 回執。

## 八格工作台雙機聯調

TM5 電腦與 Windows 主控端可由此分支各自部署。從 [八格工作台雙機部署與驗收](docs/TEAM_TM5_LAN_DEPLOYMENT.md) 開始，先跑組員 Mock，再依現場校正進行實機驗收。

## 快速開始

在已安裝 ROS 2 Humble 與 colcon 的 Ubuntu-D 中，從本儲存庫根目錄執行：

```bash
sudo apt-get install icu-devtools pulseaudio-utils
source /opt/ros/humble/setup.bash
colcon build --symlink-install --packages-select workbench_interfaces project_a_llm
source install/setup.bash
export PROJECT_A_DB="$PWD/data/workbench.sqlite3"
if [ ! -e "$PROJECT_A_DB" ]; then
  ros2 run project_a_llm inventory --init-demo
fi
python3 scripts/chat_demo.py
```

啟動器會建立 SQLite 臨時副本，並啟動控制室、Jarvis、資料庫狀態和 3D 手臂。開啟 [控制室](http://localhost:8765)，選擇 `U_A` 並開始新對話，再輸入「把我的筆放到右交付區」。按 Ctrl+C 結束示範，臨時副本會一併清除。

Jarvis 文字對話需要執行中的 Ollama 與 `qwen3.5:4b`，可用 `ollama list` 確認，或用 `ollama pull qwen3.5:4b` 下載。語音模式另需喚醒模型、Qwen3-ASR 和輸入裝置設定。手冊中的 Ubuntu-D 絕對路徑可換成你的 clone 路徑。

工作台有三位使用者。小安 U_A 使用 A 區（筆、橡皮擦），小林 U_B 使用 B 區（尺），小陳 U_C 使用 C 區（計算機）。各區可放多件物品。共用位置為工作檯桌面、左交付區、前交付區、右交付區。位置字串與通訊格式見 [節點 API](docs/NODE_API_CONTRACTS.md#位置與使用者)，舊資料庫升級行為見 [主控台操作指南](docs/CONSOLE_USER_GUIDE.md)，實際結果見 [2026-11-30 驗收紀錄](docs/ARM_CHAT_INTEGRATION.md#三區多物品驗收紀錄)。

## 文件

- [主控台操作指南](docs/CONSOLE_USER_GUIDE.md)與 [3D 模擬畫面](docs/WORKBENCH_LAYOUT.png)
- [工作台操作與交接 PDF](docs/WORKBENCH_HANDOFF.pdf)
- [ROS／HTTP 傳輸規格與交付範例](docs/NODE_API_CONTRACTS.md#交付傳輸範例)
- [手臂 v1 與 3D 模擬器操作](docs/ARM_API_V1.md)

- [架構圖、語音測試與 ROS 介面](src/project_a_llm/ROS_AGENT.md)
- [Qwen JSON 格式與草稿](src/project_a_llm/QWEN_OUTPUT_FORMAT.md)
- [控制室 Jarvis：語音喚醒、對話打斷、LLM 監控與運行方法](docs/LIVE_CHAT.md)
- [組員聲紋節點：安裝、註冊與主控台操作](docs/VOICE_DETECT_INTEGRATION.md)
- [Jarvis 現行架構圖：語音、查詢、搬運與清理桌面](docs/JARVIS_ARCHITECTURE.svg)
