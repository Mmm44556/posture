# 進度紀錄（PROGRESS）

新紀錄加在最上方。D-27 之前的紀錄在 git 歷史裡（`git show 98ff14c:docs/PROGRESS.md`）。每筆格式：

```
## YYYY-MM-DD  T-xx 任務名稱  [x | ~ | !]
- 做了什麼：
- 量測數字：
- 問題與處理：
- 下一輪注意事項：
```

---

## 待人工處理
- [x] T-100：用 Unity Hub 打開 `apps/dressing`，沒有編譯錯誤，EditMode 34/34。
- [x] T-100：接 tracker 按 Play 確認正常（2026-12-06，使用者）。
- [ ] T-103：真相機確認體型貼合與露邊處理。
- [ ] T-104：錄 3 段真人影片。
- [ ] 要跑無人值守 loop 的話：在 `.claude/settings.json` 允許 `uv`、`make`、`git` 等指令，並確認 `claude` CLI 在 PATH。

## 待人工決定
- `docs/PLAN.md` 的「候選」要做哪幾項。

## 素材待修清單
- m01 等 MakeHuman 角色的前臂比 CC0 長，體型貼合時前臂比例常被夾到下限（D-26）；可以檢查 Mixamo Hand 骨的位置。
- 衣服沒有布料權重（`_SIM_WEIGHT` 類的頂點屬性），目前從開口推（D-22）。

---

## 2026-12-06  T-101 tracker 效能量測  [x]
- 做了什麼：
  - `run_stream` 新增 `on_frame` 回呼，`PoseSolver.timings` 記錄 solver 內部各段；階段名稱在 `stream.STAGES`。
  - 新增 `tools/bench.py`（`make bench`）：不控速跑影片、跳過前 30 幀、輸出 `reports/bench.json` 與 `bench.md`；使用自己的 ring 檔與 UDP port。
  - 測試 `tests/test_bench.py`：統計、markdown、solver 階段、缺少來源，以及 rendered fixture 上的整條串流（slow）。
- 量測數字（M4，`bench_input_1080x1920_600.mp4`，model full，570 幀；**Unity Editor 同時開著**）：

  | 階段 | p50 ms | p95 ms |
  |---|---|---|
  | read | 1.8 | 2.3 |
  | pose | 14.1 | 15.5 |
  | segment | 11.0 | 23.1 |
  | vision（pose 與 segment 重疊） | 19.7 | 23.2 |
  | mask（遮罩羽化 + label） | 5.7 | 7.2 |
  | retarget | 1.7 | 1.9 |
  | ring | 5.7 | 5.9 |
  | 其他（widths、bodyfit、filter、placement、packet、light、send） | 2.0 | 2.8 |
  | **total** | **36.1** | **41.1** |

  不控速時 27.5 fps。預算是每幀 33 ms（SPEC §1）：**p50 已超過 3 ms，p95 超過 8 ms**。
- 問題與處理：
  - `uv run` 重裝套件時 `.pth` 又被標成隱藏。改成和舊專案一樣：`tracker/.venv` 是指到 `~/.local/share/venvs/arm-tracker` 的連結，venv 不在 Desktop 底下就不會被標。
- 下一輪注意事項：
  - 除了模型推論，最大的兩塊是 `mask`（在 1080×1920 全解析度上羽化）和 `ring`（每幀複製 8 MB RGBA）。開了 T-105。
  - 數字是 Unity 開著時量的。關掉 Unity 重量一次才準（`make bench`）。

## 2026-12-06  T-100 Monorepo 重構（D-27）  [x]
- 做了什麼：
  - Python 移到 `tracker/`：套件 `arm-tracker`，CLI `arm-tracker stream`（`arm.unity` → `arm.service`）。新增 `core/rig_gltf.py`（只讀骨架）、`core/gestures.py`、`core/guidance.py`（從 tryon 搬來）。
  - 退役 `arm.tryon`、`core/{bodyshape,shape_basis,monitor,shm}.py`、`assets/garments`、`assets_meta`、bench 等工具與測試；依賴移除 taichi、pygfx、wgpu、rendercanvas、trimesh、rtree。
  - Unity：複製 `/Users/mark/Unity/Postrue tracking` 到 `apps/dressing`（不含 `.git`）。共用部分（10 個 script、5 個 shader、追蹤骨架 glb、4 個測試、2 個協定 fixture）連同 `.meta` 搬到 `packages/com.armirror.tracking`；dressing 的 asmdef 改名 `ArmMirror.Dressing`；manifest 用 `file:` 引用套件並列入 `testables`；測試裡的路徑改成 `Packages/com.armirror.tracking/...`（`FrameRingTests` 用 `FileUtil.GetPhysicalPath` 換成實際路徑）。
  - 清理（使用者確認正常運作後）：
    - 舊的 Unity 專案與 CLO 下載的 T 恤移到垃圾桶；
    - 刪除舊 venv（`~/.local/share/venvs/armirror` 與 `posture/.venv` 連結）；
    - 刪除 tryon 時代的 `tracker/reports`，只留 `bench_input_1080x1920_600.mp4` 給 T-101；
    - 刪除 CLO 轉換工具 `clo_garment.py`；
    - Unity 刪除沒用到的 `TextMesh Pro`、`Settings/Lighting Settings.lighting`、`Settings/Postprocessing Profile.asset`。
  - 文件：CLAUDE.md、README、SPEC、新的 PROTOCOL、ASSETS、PLAN、PROGRESS 重寫；DECISIONS 加狀態表、D-27、新的依賴表。根目錄 Makefile 轉呼叫 tracker。
- 量測數字：tracker `make check` 通過（186 個測試）；Unity EditMode 34/34（共用套件 + dressing），場景沒有遺失的 script；`check_licenses.py`：28 個 runtime 套件全部可商用。
- 問題與處理：
  - 新的 `tracker/.venv` 裡 `.pth` 檔被標了 macOS 的 hidden 旗標，Python 會跳過它，結果 `import arm` 失敗。T-101 起 venv 改放 `~/.local/share/venvs/arm-tracker`（`.venv` 是連結）。
  - `check_licenses.py` 的根套件名從 `arm` 改成 `arm-tracker`。
- 下一輪注意事項：
  - 第一次打開新專案時 Unity 開的是空白 Untitled 場景（場景記錄不在複製過來的資料裡），要手動開 `Assets/Scenes/ArmMirror.unity`。
  - MCP 的 instance 清單可能還是舊的，用 `set_active_instance 6400` 指定。
  - `cloth_fixture.json`、`gesture_fixture.json` 是凍結的，產生它們的 Python 程式已移除；不要再找 `export_unity_fixture.py`。
