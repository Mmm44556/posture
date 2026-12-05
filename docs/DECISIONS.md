# 決策紀錄（DECISIONS）

已定案的決策不要推翻。要改的話在 PROGRESS「待人工決定」提出，由人工決定後在這裡追加新條目。

## D-01 走即時 3D 路線，不用擴散模型做即時畫面
擴散模型（IDM-VTON、CatVTON、FASHN VTON 等）每張要好幾秒，無法即時跟動。即時畫面用「姿態追蹤 + 骨架驅動 3D 衣服 + 合成」，跟 ZERO10 的做法同一類。擴散模型只可能用在「拍照」功能（M9，預設關閉）。

## D-02 全部用 Python
runtime 不用 Unity/Godot/Unreal。重運算用 Taichi（Metal 後端）與 numpy，渲染用 pygfx（wgpu → Metal）。

## D-03 開發與目標平台
開發機：Mac M4 / 48GB。v1 目標也是 Apple Silicon Mac。不得在 runtime 引入只能跑 CUDA 的依賴。

## D-04 姿態與分割用 MediaPipe；rtmlib 為選配
MediaPipe 一套就有 33 點姿態、3D world 座標與人像分割，Mac 上 `pip install` 可用。MMPose 本體不用（mmcv 在 Apple Silicon 難裝、上游最後版本 v1.3.2 停在 2024 年），要用 RTMPose/RTMW 時走 rtmlib + onnxruntime。

## D-05 不用 SMPL 系列
SMPL/SMPL-X/MANO 非商用授權，且禁止用於訓練商用模型；輸出 SMPL 參數的 HMR 模型（HMR 2.0、TokenHMR、SMPLer-X、ROMP、HybrIK、WHAM 等）同樣不能用。本專案的人體與體型使用素材自帶的 `TRYON_BODY_v1`（CC0）與 `body_shape_basis.json`。需要更精細的人體模型時，候選是 Anny（Apache-2.0）或 MHR（Apache-2.0）。

## D-06 不用非商用授權的試穿模型
IDM-VTON、CatVTON、OOTDiffusion、StableVITON（CC BY-NC-SA）與基於 FLUX.1-dev 的模型都不得使用。拍照功能候選是 FASHN VTON v1.5（Apache-2.0），自架在雲端 GPU。

## D-07 蒙皮自己做，渲染器只畫靜態網格
pygfx 是否支援骨架蒙皮與 sparse morph target 不作為依賴。蒙皮、體型、碰撞、布料都在我們的程式中算好，每幀更新頂點緩衝。好處：渲染器可替換、所有變形都能 headless 測試。

## D-08 素材不改，問題在 runtime 修
`assets/` 為使用者提供的原始素材，程式不寫入。已知瑕疵（ASSETS.md A1–A10）用碰撞推出等 runtime 方法處理，同時記入素材待修清單交給美術。

## D-09 影像不出本機
相機影像與使用者照片只在本機處理。拍照功能（會上傳到自架端點）預設關閉，開啟需告知同意。

---

## 依賴授權表
新增依賴時追加一列。授權以套件官方 LICENSE 為準，由 `tools/check_licenses.py` 自動檢查。

| 套件 | 用途 | 授權 | 備註 |
|---|---|---|---|
| hatchling | 建置後端（僅建置） | MIT | 不進 runtime |
| pytest, ruff | 開發/測試 | MIT | dev group，不進 runtime |
| numpy, scipy | 數值 | BSD | |
| opencv-python | 相機、影像、solvePnP | Apache-2.0 | |
| mediapipe | 姿態、分割 | Apache-2.0 | 模型檔另記於下 |
| taichi | 蒙皮、碰撞、布料 | Apache-2.0 | `ti.metal`；CI 用 `ti.cpu` |
| pygfx, wgpu-py, rendercanvas | 渲染 | BSD-2-Clause（安裝時確認） | |
| pygltflib | glTF 讀取 | MIT | |
| trimesh | 測試/工具用幾何查詢 | MIT | 不進熱路徑 |
| rtmlib（選配） | RTMPose/RTMW 推論 | Apache-2.0 | 權重訓練資料授權需另行確認 |
| onnxruntime（選配） | rtmlib 後端 | MIT | |

| 模型/素材 | 授權 | 備註 |
|---|---|---|
| MediaPipe pose_landmarker lite/full/heavy（float16/1） | Apache-2.0 | 官方 model card「BlazePose GHUM 3D」（2021-04）。授權欄位查自 huggingface.co/litert-community/MediaPipe-PoseLandmarker-*（與 Google 檔案相同的鏡像）；Google 原始 PDF 原文未逐字核對。model card 的 out-of-scope：監控、身分辨識、攸關生命的決策；單人、4 m 內。sha256 寫在 `tools/fetch_models.py` |
| MediaPipe selfie_multiclass_256x256（float32/1） | Apache-2.0 | 官方 model card「Multiclass Segmentation」（2023-05），查證方式同上。類別：0 背景、1 頭髮、2 身體皮膚、3 臉部皮膚、4 衣服、5 其他（T-32 仍要從 metadata 驗證） |
| TRYON_BODY_v1 | CC0 | Blender Studio Human Base Meshes v1.4.1 |
| garments/* | internal（作者 blender-mcp） | 商用前需確認貼圖來源 |
