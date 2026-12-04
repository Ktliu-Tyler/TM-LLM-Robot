# Project A 工作台位置規格

本規格供主控端與 TM5 端統一 SQLite、ROS 2、HTTP、測試介面與校正設定中的位置。位置 ID 區分大小寫，請原樣使用。

## 工作台平面

```text
                 手臂後方
          A 區              B 區
        ┌────┬────┐       ┌────┬────┐
        │ A1 │ A2 │       │ B1 │ B2 │
        ├────┼────┤       ├────┼────┤
        │ A3 │ A4 │       │ B3 │ B4 │
        └────┴────┘       └────┴────┘

                    Robot
Place_L            Workbrench            Place_R
                    手臂前方
```

| 類型 | 有效 ID | 用途 |
| --- | --- | --- |
| A 區收納 | `A1`、`A2`、`A3`、`A4` | 每格最多一件 |
| B 區收納 | `B1`、`B2`、`B3`、`B4` | 每格最多一件 |
| 交付 | `Place_L`、`Place_R` | 依圖分為左、右兩側 |
| 桌面 | `Workbrench` | 手臂前方的工作檯桌面與歸還取物入口 |

`Workbrench` 是約定的拼字。`A`、`B` 可以作為使用者收納區或查詢群組。中文名稱可用於 UI 顯示與語音，例如「左交付區」解析成 `Place_L`。

## 介面與資料庫欄位

- Arm v1 的 `source_location` 和 `target_location` 使用表中的精確 ID。指令、事件的 `object_location`、狀態快照及跨機庫存同步使用相同位置。未確認的現址以 `UNKNOWN` 表示，夾爪持有以 `GRIPPER` 表示，兩者是物品狀態。
- SQLite 的 `locations.location` 與 `objects.location` 使用同一套 ID。SQLite 與 Inventory 查詢結果的 `home_location` 使用八個收納格之一，或以空值表示尚未登記。
- 一筆 `retrieve` 由 TM5 端查詢物品現址及 `home_location`，來源須為 `Workbrench`，目的地是物品的確切收納格。搬運到桌面或交付區只更新現址，保留原始儲位。
- 測試物品初始配置為筆 `P01 → A1`、橡皮擦 `E01 → A4`、立可帶 `CT01 → B1`、筆芯盒 `LEAD01 → B2`。物品 ID 與更換規則見 [預設物品規格](WORKBENCH_DEFAULT_INVENTORY.md)。

例如，將筆從 A1 交付到左側時，`object_id` 為 `P01`，`source_location` 為 `A1`，`target_location` 為 `Place_L`。成功回報後，現址為 `Place_L`，原始儲位仍是 `A1`。

## 舊資料與兩端更新

| 既有記錄 | 轉換方式 |
| --- | --- |
| `工作檯桌面`、`工作台桌面` | `Workbrench` |
| `左交付區`、`右交付區` | 分別為 `Place_L`、`Place_R` |
| `前交付區` 或沒有方向的 `交付區` | 現址改為 `UNKNOWN`，由操作員核對後重新登記 |
| 舊 A／B 區域 | 已知示範物品在對應區域時採上表格號。其餘無法定位的現址登記為 `UNKNOWN`，無法定位的原始儲位留空。 |

先備份 SQLite 再升級，保留既有的有效格號。主控端與 TM5 端在同一輪聯調套用此規格。TM5 端需同步更新 `arm_protocol.py` 的歸還來源、相機 `sources`、`tm.initial_objects`、`tm.destinations` 及測試請求。平面圖只定義名稱與相對位置，實機座標採用現場校正。

## 驗收順序

1. 模擬模式發布八格庫存，確認每件物品的現址和原始格號正確。
2. 測 `A1 → Workbrench`、`Workbrench → Place_L` 和回填狀態。另以空位驗證 `Place_R`，並確認 A4、B4 都可選用。
3. 將測試物品登記在 `Workbrench`，執行 `retrieve`，確認回到該物品的原始格號。
4. 在現場校正與確認操作者後做實機驗收，核對實機回執、物品現址及原始格號。
