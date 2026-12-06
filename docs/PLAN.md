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

### [ ] T-105 tracker 每幀在 33 ms 內
- deps：T-101
- 做什麼：T-101 量到 total p50 36 ms、p95 41 ms（1080×1920，Unity 同時開著）。先在關掉 Unity 的狀態重量。如果還是超過預算，先處理模型以外的部分：
  - `mask`（5.7 ms）：遮罩在分割工作解析度羽化，或只在遮罩的範圍內算，再放大。
  - `ring`（5.7 ms）：減少每幀的複製（例如 RGB 直接寫進 slot，或 alpha 另外寫）。
  - 不能改變 ring 的格式（`docs/PROTOCOL.md`），除非另開決策。
- 驗收：
  - 輸出和改之前一樣：遮罩差異在 1/255 以內，ring 的像素相同。
  - `[M4]` `make bench`（關掉 Unity）的 total p95 ≤ 33 ms，數字寫進 PROGRESS。

### [ ] T-102 每個 app 的設定檔
- deps：T-100
- 做什麼：tracker 能用 `--config` 讀 app 專用的設定（例如 `apps/dressing/tracker.toml`：要不要遮罩、label、體型貼合），讓不同 app 不用記一串 `--no-*` 參數。只加讀取路徑與範例檔，不改預設值。
- 驗收：`test_config.py` 測試讀 app 設定檔並覆寫；README 寫怎麼用。

## 從重構前延續的 [HUMAN] 項目

### [~] T-103 [HUMAN] 真相機確認體型貼合與露邊處理（D-26）
- 做什麼：先讓鏡頭看空場景幾秒（累積背景 plate），再走進去；站好約 5 秒讓長度、寬度收斂；看肩、腰、上臂的真衣服是否被蓋住或補掉；K 鍵、W 鍵前後比較。
- 驗收：`[HUMAN]` 在 PROGRESS 記錄結果與截圖位置。

### [~] T-104 [HUMAN] 真人錄影 fixtures
- 做什麼：`cd tracker && uv run python tools/record_fixture.py --name front_slow`（以及 `turn_side`、`fast_raise`），各 20–30 秒，在 `tracker/fixtures/real/README.md` 記錄拍攝條件。
- 驗收：`[HUMAN]` 影片在 `tracker/fixtures/real/`（> 20 MB 用 Git LFS 或放外部）。

---

## 候選（未排入，需要使用者決定）
來自 2026-12-06 和 ZERO10 比較的差距分析。使用者決定要做哪一項時，改寫成上面格式的任務。
- dressing：接觸陰影與調色，讓衣服和相機畫面融合。
- dressing：拍照與分享（本機產生圖片 + QR code；不得上傳雲端，除非另有決定）。
- dressing：活動流程（待機吸引畫面、閒置重置、一位結束換下一位）。
- dressing：f03、f05 等長裙、寬鬆衣服的布料模擬。
- dressing：袖子在舉手時的變形（寬袖子 + 肩部 LBS 的問題，不是追蹤誤差）。
- tracker：臉部資料（MediaPipe Face Landmarker blendshape）作為可選欄位，給 face_tracking 用。
