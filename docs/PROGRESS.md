# 進度紀錄（PROGRESS）

新紀錄加在最上方。每筆格式：

```
## YYYY-MM-DD  T-xx 任務名稱  [x | ~ | !]
- 做了什麼：
- 量測數字：
- 問題與處理：
- 下一輪注意事項：
```

---

## 待人工處理
- [x] T-02：把 `封存.zip` 解壓到 `assets/`（2026-12-05 確認 `assets/body/`、`assets/garments/` 已在）
- [ ] 設定 `.claude/settings.json` 權限，讓無人值守 loop 不會每輪停下等確認（見 README 步驟 4）
- [ ] 安裝 Claude Code CLI（`claude` 目前不在 PATH，`loop.sh` 需要它）

## 待人工決定
（loop 遇到驗收條件疑義或需要決策時寫在這裡）

## 素材待修清單（交給美術）
- A1 外套立領綁在 head，改綁 neck_01 / spine_03
- A2 上衣手肘、A3 褲子膝蓋：加密網格、調權重
- A4 球鞋鞋口外推
- A5 外套領口加大（疊帽 T 時）
- A6 鞋子焊接頂點、左右共用材質
- A7 底色貼圖改 JPEG/WebP
- 補上 `_REGION` 編號對照表；確認 garments 的授權與貼圖來源

---

## 2026-12-05  T-04 依賴授權表  [x]
- 做了什麼：加入核心 runtime 依賴（numpy、scipy、mediapipe、taichi、pygfx、wgpu、rendercanvas、pygltflib），trimesh 放 dev group。`tools/check_licenses.py`：檢查 `arm` 的 runtime 依賴樹（評估 marker），授權依序取自 License-Expression → classifier → License 欄位 → dist-info 內 LICENSE 檔的內文；GPL/AGPL/非商用/研究限定就失敗，判斷不出來的也失敗（要人工確認後加進 `OVERRIDES`）。`--all` 檢查所有已安裝套件，`--markdown` 輸出表格。已加入 `make check`。DECISIONS 依賴表補上版本，並附 45 個套件的完整明細；新增 D-10（不另裝 opencv-python）。
- 測試：`tests/test_check_licenses.py`（分類規則 15 例、依賴樹範圍、實際環境通過）。
- 量測數字：runtime 45 個套件、全部已安裝 50 個套件，都通過。
- 問題與處理：mediapipe 帶入 `opencv-contrib-python`，所以不另裝 `opencv-python`（見 D-10）。certifi 是 MPL-2.0，判定為可商用。
- 下一輪注意事項：M0 完成。下一個任務是 T-10（glTF 解析器）。新增依賴後跑 `make licenses` 確認，並更新 DECISIONS 的明細表。

---

## 2026-12-05  T-03 模型下載工具  [x]
- 做了什麼：`tools/fetch_models.py` 從 `storage.googleapis.com/mediapipe-models` 下載固定版本（`/1/`，不用 `latest`）：pose_landmarker lite/full/heavy、selfie_multiclass_256x256。檢查大小與 sha256，先寫到 `.part` 暫存檔，驗證通過才換名。預設下載 full + 分割模型，`--pose all` 會下載三種姿態模型。
- 測試：`tests/test_fetch_models.py` 用 `file://` 網址，不需要網路。涵蓋：重複執行不重新下載、hash 不符時報錯且不留下檔案、壞掉的舊檔會被換掉、網址都是固定版本。
- 量測數字：lite 5.8MB、full 9.4MB、heavy 30.7MB、selfie 16.4MB，已實際下載驗證。
- 問題與處理：授權（兩者都是 Apache-2.0）查自 Hugging Face litert-community 鏡像頁上的 model card 摘要，Google 原始 PDF 原文沒有逐字讀到。已記入 DECISIONS。
- 下一輪注意事項：model card 列出的 out-of-scope 用途是監控和身分辨識，跟本產品無衝突。

---

## 2026-12-05  T-02 素材就位與驗證  [x]
- 做了什麼：`src/arm/tryon/manifest.py`（`expected_files / missing_assets / check_assets`，清單 = ASSETS.md 列出的人體檔案 + `index.json` 裡每件衣服 + 預期的 8 件衣服）；`tests/test_assets_present.py`。
- 量測數字：無。
- 問題與處理：無。素材已在 `assets/`。
- 下一輪注意事項：缺檔時 `MissingAssetsError` 會逐行列出缺的相對路徑。

---

## 2026-12-05  T-01 建立專案  [x]
- 做了什麼：`git init`；`pyproject.toml`（uv、Python 3.11、hatchling、`src/arm`）、`.python-version`、`Makefile`（check / test-fast / bench）、ruff 與 pytest 設定（marker：slow、gpu、m4，`--strict-markers`）、`.gitignore`；`src/arm/config.py`（dataclass，優先序：預設 < `config.toml` < `--set key=value`，未知 key 報錯）；CLI `arm-tryon`（`--config/--set/--source/--headless/--out/--sync/--print-config`，管線尚未實作時回傳 1）；`tools/bench.py` 佔位（T-80 實作）。
- 測試：`tests/test_project.py`（`--help` 回傳 0）、`tests/test_config.py`、`tests/test_layering.py`（AST 掃描 `arm/core` 不 import `arm.tryon`，含相對 import）。`make check` 綠，7 passed。
- 量測數字：無。
- 問題與處理：專案在 iCloud 同步的 Desktop，iCloud 會把 `.venv` 裡的 `.pth` 標成 hidden，Python 就會跳過它們，導致 `import arm` 失敗。處理方式：venv 實體放在 Desktop 以外的 `~/.local/share/venvs/armirror`，`.venv` 是指向它的 symlink（改名 `.venv.nosync` 無效，試過了）。重建 venv 時要保留這個做法，或把整個專案移出 iCloud 同步的資料夾。runtime 依賴目前為空，各任務需要時再加（先查授權、記到 DECISIONS）。
- 下一輪注意事項：T-02 素材已就位，直接寫 `tests/test_assets_present.py`。之後 T-03、T-04 也可開始。

## 2026-12-05  初始化
- 建立文件：CLAUDE.md、SPEC、ASSETS、PLAN、DECISIONS、LOOP_PROMPT。
- 素材已檢測（結果見 ASSETS.md）。
- 下一輪注意事項：從 T-01 開始。
