# 計畫（PLAN）

唯一的任務來源。D-27（monorepo）之後重新編號，從 T-100 開始；之前的任務（T-01–T-86、M0–M9）和紀錄在 git 歷史裡（commit `98ff14c` 以前）。

狀態：`[ ]` 未做、`[x]` 完成、`[~]` 自動化部分完成但有 `[HUMAN]` 待確認、`[!]` BLOCKED。
標記：`[HUMAN]` 需要人工操作或目視確認，loop 不能自行勾選；`[M4]` 數字只在 Mac M4 上量測才有效。

`apps/face_tracking`、`apps/avatar_tracking` 由使用者自己開發，loop 不排這兩個 app 的任務，除非使用者在這裡加上。

---

## M10 Monorepo

### [x] T-100 Monorepo 重構（D-27）
- 做什麼：Python 移到 `tracker/`（CLI `arm-tracker`、套件 `arm.service`），退役 `arm.tryon` 與相關依賴；Unity 共用部分抽成 `packages/com.armirror.tracking`；試穿 app 放 `apps/dressing`；`apps/face_tracking`、`apps/avatar_tracking` 留空；文件重寫。
- 驗收：
  - `make check` 通過。
  - `arm.core` 不 import `arm.service`（`test_core_isolation.py`）。
  - 協定 fixture 的正本只有一份（套件的 `Tests/Editor/Fixtures/`），Python 測試會檢查是否過期。
  - `apps/dressing` 在 Unity 開得起來、沒有編譯錯誤，EditMode 測試全部通過（共用套件 + dressing，共 34 個）。
  - `[HUMAN]` `cd tracker && uv run arm-tracker stream --source webcam` 加 dressing Play：畫面、姿勢、遮擋、換裝、體型貼合都和重構前一樣。

### [x] T-101 tracker 效能量測
- deps：T-100
- 做什麼：bench 工具隨 tryon 移除了。新寫 `tracker/tools/bench.py`：用影片或 `fixtures/rendered` 跑 `run_stream`（不送 UDP 也可以，用假的 sender），記錄每幀各階段耗時（讀來源、姿態、分割、retarget、placement、體型貼合、寫 ring、送封包），輸出 p50/p95 到 `reports/bench.json`。根目錄 `make bench` 呼叫它。
- 驗收：有測試確認輸出格式與階段名稱；`[M4]` 在 PROGRESS 記錄 1080p 影片的數字，和 SPEC §1 的預算比較。

### [x] T-105 tracker 每幀在 33 ms 內
- deps：T-101
- 做什麼：T-101 量到 total p50 36 ms、p95 41 ms（1080×1920，Unity 同時開著）。先在關掉 Unity 的狀態重量。如果還是超過預算，先處理模型以外的部分：
  - `mask`（5.7 ms）：遮罩在分割工作解析度羽化，或只在遮罩的範圍內算，再放大。
  - `ring`（5.7 ms）：減少每幀的複製（例如 RGB 直接寫進 slot，或 alpha 另外寫）。
  - 不能改變 ring 的格式（`docs/PROTOCOL.md`），除非另開決策。
- 驗收：
  - 輸出和改之前一樣：遮罩差異在 1/255 以內，ring 的像素相同。
  - `[M4]` `make bench`（關掉 Unity）的 total p95 ≤ 33 ms，數字寫進 PROGRESS。

---

目前沒有排定的任務。2026-12-06 使用者決定：「做跟運行專案必要的需求就好，其他部分不用做」。原本的 T-102（每個 app 的設定檔）、T-103、T-104（真相機與錄影的 [HUMAN] 項目）和「候選」清單都取消；之後要做新功能時，由使用者在這裡加任務。
