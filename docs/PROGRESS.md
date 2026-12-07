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
- [ ] 要跑無人值守 loop 的話：在 `.claude/settings.json` 允許 `uv`、`make`、`git` 等指令，並確認 `claude` CLI 在 PATH。

## 待人工決定

## 素材待修清單
- m01 等 MakeHuman 角色的前臂比 CC0 長，體型貼合時前臂比例常被夾到下限（D-26）；可以檢查 Mixamo Hand 骨的位置。
- 衣服沒有布料權重（`_SIM_WEIGHT` 類的頂點屬性），目前從開口推（D-22）。

---

## 2026-12-07  Windows 也能接上同一套串流（D-29）  [x]
- 做了什麼：
  - 畫面 ring 預設路徑：macOS 維持 `/tmp/armirror.ring`；Windows 用 `%LOCALAPPDATA%\armirror\armirror.ring`。Writer 會建父目錄。
  - Unity 場景裡存的 `/tmp/armirror.ring` 在開啟時換成該平台預設（`RingPaths`）。`CameraBackground` 與 `FaceTrackingView` 都走這條。
  - 權限測試的 `0600` 只在非 Windows 上檢查。
- 量測數字：`make check` 206 個測試通過。開著的 dressing Editor 已編譯新腳本，Play 仍讀到 `/tmp` 的 ring（1024×768）。`RingPathTests` 還沒在 Test Runner 裡跑。
- 問題與處理：這台機器是 macOS，Windows 的真相機和 Unity Play 還沒跑過。
- 下一輪注意事項：在 Windows 上 `uv sync`、`arm-tracker stream --source webcam`，確認 stderr 印出的 ring 路徑和 Unity 對得上。

## 2026-12-06  face_tracking 基礎架構（D-28）  [x]
- 做了什麼：
  - tracker：`core/face.py`（MediaPipe FaceLandmarker、臉部封包），`--face` 時每幀送到 port 50556；`fetch_models.py` 加 `face_landmarker.task`（sha256 核對）；bench 多一個 `face` 階段。
  - 共用套件：`FacePacket`、`FaceReceiver`、`FacePacketTests`、協定 fixture `face_packet.json`。
  - `apps/face_tracking`：Unity 專案（設定從 dressing 複製、套件精簡），`FaceTrackingView` + `FaceLandmarkGraphic`，場景由 `FaceSceneBuilder` 產生。
- 量測數字：`make check` 204 個測試通過；Unity EditMode：face_tracking 16/16（共用套件 14 + app 2），dressing 37/37。
- 問題與處理：
  - 第一次 batch mode 跑測試加了 `-nographics`，`LeakFillTests` 需要 GPU 所以失敗；拿掉後通過。
  - Unity 自己改了 dressing 的 `ProjectSettings.asset`（拿掉 `SENTIS_ANALYTICS_ENABLED`），還原，不 commit。
- 下一輪注意事項：
  - `[HUMAN]` 真相機確認（使用者 2026-12-06 確認正常，含不加 `--no-mask`）：`arm-tracker stream --source webcam --face --no-mask` + face_tracking Play，點要貼在臉上、鏡像方向正確、轉頭和離開畫面時點會跟著或消失。
  - 修正（真相機回報）：不加 `--no-mask` 時畫面偏移、跳動，背景變暗。原因：(1) tracker 重啟換了 ring 格式（有／無 label 平面）時，`FrameRingReader` 在「檔案已改大小、新標頭還沒寫」的瞬間重開，讀到舊的 slot 間距；`IsStale` 現在也比對 slot 間距、label 尺寸、writer pid。(2) ring 的 alpha 是遮擋遮罩，RawImage 把它當透明度；改用 `ArmMirror/UIOpaque` shader 不透明顯示。(3) 開專案停在 Untitled 時自動開 FaceTracking 場景。
  - 有臉時臉部模型的耗時還沒量過（沒有可用的臉部影片）。

## 2026-12-06  收尾：可以從乾淨的 clone 執行  [x]
- 做了什麼：在 scratchpad 從頭 clone、`uv sync`、`fetch_models.py`、`make check`、`arm-tracker stream`（圖片資料夾）。
  - 修正：兩個測試用的是 lite 模型，但 `fetch_models.py` 預設只下載 full，照 README 做會失敗。改成用 full。
  - README 加上需求（uv、Git LFS、Unity 版本）、clone 與 `git lfs pull`、第一次開 Unity 要手動開場景、`.venv` 隱藏的處理。
  - PLAN 依使用者決定只留必要項目：T-102、T-103、T-104 與候選清單取消。
- 量測數字：乾淨 clone 下載模型後 196 個測試全過；串流 4 幀，全部送出並寫進 ring。

## 2026-12-06  T-105 tracker 每幀在 33 ms 內  [x]
- 做了什麼（輸出都和改之前一樣，只換實作）：
  - `ring`：`px[..., :3] = rgb; px[..., 3] = mask` 兩次跨步寫入，改成一次 `cv2.mixChannels`（沒有遮罩時用 `cvtColor RGB2RGBA`）。寫出的位元組完全相同，Python 測試重新產生的協定 fixture 也一致。
  - `mask`：`occluder_alpha` 從 numpy 的 clip / ×255 / astype 改成 OpenCV（`minMaxLoc`、`GaussianBlur`、`convertScaleAbs`）。和舊算法比最多差 1/255（只有剛好 .5 的值，四捨五入方式不同）；bench 影片上完全相同。
  - label 平面：`person_clothes_labels` 改用 `convertScaleAbs` + `merge`，同樣最多差 1/255。
  - 測試：舊算法當參考的對照測試（遮罩、ring 像素含非連續的 RGB view、label）。
- 量測數字（M4，`make bench`，1080×1920，570 幀，model full）：

  | 階段 | 改前 p50 / p95 | 改後 p50 / p95 |
  |---|---|---|
  | mask | 5.6 / 6.8 | 2.6 / 3.8 |
  | ring | 5.7 / 5.9 | 1.4 / 1.4 |
  | **total** | **35.8 / 40.6** | **27.6 / 32.6** |

  連續 4 次的 total p95：32.1、32.4、32.3、32.6 ms，都在 33 ms 內。p50 有約 5 ms 餘裕。
- 試過、沒採用：
  - 分割前先把畫面縮到工作解析度：反而變慢（13.4 vs 8.9 ms），機率最多差 0.71。
  - pose 改 lite 模型：total 沒變快，因為瓶頸是跑分割模型的那些幀。
  - `assemble` 的 clip 改 `THRESH_TRUNC`：結果相同但只省 0.1 ms，沒必要。
- 問題與處理：量測時 Unity Editor 的程序其實還在（視窗關了但程序沒結束，閒置）。完全結束後數字只會更好。
- 下一輪注意事項：
  - 剩下的 p95 幾乎都是分割模型本身（MediaPipe 推論 17.6 ms，它內部產生全解析度的 6 張遮罩），和 pose 同時跑。分割每 2 幀跑一次，所以那些幀是 p95。
  - 要更多餘裕需要改行為（分割每 3 幀跑一次，或降低相機解析度）。**使用者決定不再優化**（2026-12-06：「優化的部分可以不用做了」），不要再開這類任務。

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
