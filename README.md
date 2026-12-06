# 韓文學習字幕擷取系統

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![EasyOCR](https://img.shields.io/badge/OCR-EasyOCR-orange)](https://github.com/JaidedAI/EasyOCR)
[![KoNLPy](https://img.shields.io/badge/NLP-KoNLPy%20%7C%20Mecab--ko-blue)](https://konlpy.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey)](#安裝與啟動)

從韓語影片取出字幕，斷詞後查韓中字典，對應回影片時間點，做成可查詢、可收藏、可匯出的單字表。

看韓語影片學單字，通常要暫停、抄字幕、再查字典。這個系統把這三步自動化。

- 專題報告：[presentation/專題報告.pptx](presentation/專題報告.pptx)
- 參考文獻：[presentation/參考論文綜述.md](presentation/參考論文綜述.md)
- 前後端介面規格：[FRONTEND_BACKEND_DATASHEET.md](FRONTEND_BACKEND_DATASHEET.md)

## 系統架構

系統有兩條處理路線，共用同一個後端、字典與網頁介面。

- **學習模式**：網頁介面使用。選一種辨識方式，產生字幕時間軸，直接用來學習。
- **研究管線**：用來做實驗與比較。逐階段處理並保存中間結果，可同時比較多個斷詞引擎。

```mermaid
flowchart LR
    subgraph IN["輸入"]
        V["本機影片<br/>MP4 / MKV / MOV / AVI"]
        Y["YouTube 連結"]
    end

    subgraph LEARN["學習模式"]
        L1["本機 OCR<br/>EasyOCR"]
        L2["本機語音<br/>Whisper"]
        L3["Gemini OCR / 語音<br/>需自備金鑰"]
        L4["讀取 YouTube<br/>韓文字幕"]
    end

    subgraph RES["研究管線"]
        R1["取樣 → 前處理 → OCR<br/>→ 時序去重 → 斷詞"]
    end

    D[("韓中字典<br/>約 5.6 萬詞條")]
    UI["網頁介面<br/>時間軸 · 查詞 · 收藏"]
    CSV["CSV<br/>可匯入 Anki"]

    V --> L1 & L2 & L3
    Y --> L4
    V --> R1
    L1 & L2 & L3 & L4 -->|字幕與時間| D
    R1 --> D
    D --> UI --> CSV
```

後端用 FastAPI，工作狀態存在 SQLite，伺服器重啟後仍可查詢。前端是原生 HTML、CSS、JavaScript，由後端直接提供。

## 功能

**取得字幕**

| 方式 | 說明 | 需要 API |
| --- | --- | --- |
| 本機 OCR | EasyOCR 讀取畫面下半部的字幕 | 否 |
| 本機語音 | faster-whisper 辨識韓語語音（tiny / base / small） | 否 |
| Gemini OCR、Gemini 語音 | 傳送截圖或分段音軌給 Gemini 辨識 | 是 |
| YouTube | 讀取影片的韓文字幕，人工字幕優先 | 否 |

預設只處理影片前 60 秒，可改為前 3 分鐘或整支影片。

**學習介面**

- 字幕時間軸：點時間跳到該句。
- 三行字幕閱讀：上一句、目前句、下一句，跟隨影片播放。
- 點字查詢：顯示詞性、中文釋義與字典例句。YouTube 影片若有中文字幕，用來輔助挑選符合本句的釋義。
- 單字收藏：存在瀏覽器，可匯出 CSV。
- 選用 Gemini：判斷單字在本句中的意思。金鑰只存在伺服器記憶體，不寫入檔案。

**字典**

國立國語院《한국어기초사전》XML，建成 SQLite 索引，約 5.6 萬詞條。部署時自動建立。

**硬體**

有 NVIDIA GPU 時，研究管線的 OCR 使用 CUDA；沒有時改用 CPU。學習模式的本機辨識使用 CPU。

## 安裝與啟動

需要：

- Python 3.10 以上
- Java JDK 11 以上，建議 17（KoNLPy 需要）
- Git

```powershell
git clone https://github.com/Senrinel/Graduation-Project.git
cd Graduation-Project
Set-ExecutionPolicy RemoteSigned -Scope CurrentUser -Force
.\deploy.ps1
.\start.bat
```

`deploy.ps1` 依序完成：

1. 檢查 Python 版本
2. 建立虛擬環境 `.venv`
3. 安裝套件
4. 偵測 GPU
5. 檢查 Java
6. 建立字典索引
7. 執行自動測試

`start.bat` 啟動伺服器，並開啟 `http://127.0.0.1:8000`。

Linux 使用 `deploy.sh` 與 `start.sh`。

**選用元件**

- 本機語音與影片轉檔：`python -m pip install -r requirements-media.txt`。首次使用時下載模型，存放在 `data/models/`。
- 研究管線的 LLM 通道（Channel 2、3）：另外安裝 [Ollama](https://ollama.com/)。

## 研究管線與設計決策

研究管線在 `/api/upload` 不指定辨識方式時執行；各階段也可用 `scripts/run_phase*.py`、`scripts/run_channel*.py` 單獨執行。預設讀取全畫面，可在 `config/settings.py` 的 `ROI_OVERRIDES` 為特定影片指定裁切區域。

```mermaid
flowchart LR
    A["影格取樣<br/>OpenCV，3 FPS"] --> B["灰階 + CLAHE"]
    B --> C["EasyOCR<br/>GPU 優先"]
    C --> D["時序去重<br/>模糊比對，τ = 1 秒"]
    D --> E["Komoran 斷詞<br/>+ 字典比對"]
    E --> F["CSV 匯出"]
```

預設值都來自 `experiments_v2/` 的實驗（E1–E5），設定集中在 `config/settings.py`。

### 實驗設計

- **測試集**：9 支 YouTube 韓語影片，依字幕難度分易、中、難各 3 支，每支取 300 秒（`experiments_v2/testset.yaml`）。
- **標準答案**：影片的人工韓文 CC。每支抽 20 句與畫面上的燒錄字幕人工比對，9 支都有 18 句以上一致。
- **指標**：OCR 用字元錯誤率（CER），採樣用字幕召回率，去重用片段 F1，斷詞用詞彙 F1。
- **判定**：每個實驗事先訂好選擇規則，差異以逐支影片的成對 t 檢定確認。

```mermaid
flowchart LR
    E1["E1 前處理<br/>→ CLAHE"] --> E2["E2 採樣率<br/>→ 3 FPS"]
    E2 --> E3["E3 時序去重<br/>→ 模糊比對 τ=1s"]
    E3 --> E4["E4 斷詞路線<br/>→ Komoran"]
    E4 --> E5["E5 端到端<br/>驗證耗時與品質"]
```

每個實驗沿用前一個實驗的結論。完整數據、圖表與判讀在 `experiments_v2/results/`，摘要見 [SUMMARY.md](experiments_v2/results/SUMMARY.md)。

重新執行：`.\.venv\Scripts\python.exe experiments_v2/run_all.py`（需先把測試影片放到 `experiments_v2/data/videos/`，影片不在版本庫中）。

### E1 前處理：灰階 + CLAHE

| 方式 | 平均 CER | 前處理耗時（每張） |
| --- | --- | --- |
| 原始彩色 | 46.0% | 0.2 ms |
| 灰階 | 45.6% | 0.7 ms |
| **灰階 + CLAHE** | **45.4%** | 2.0 ms |
| CLAHE + 去雜訊 | 45.7% | 222.7 ms |
| Otsu 二值化 | 55.6% | 2.2 ms |

- CLAHE 的 CER 最低，依規則採用。它和原始、灰階的差距不顯著，作用是不讓結果變差。
- 去雜訊讓總耗時變成 1.77 倍，CER 沒有改善，預設關閉。
- Otsu 二值化的 CER 高 9.5 個百分點（p = 0.033），不採用。

### E2 採樣率：3 FPS

| 採樣率 | 召回率（全部） | 召回率（中級） | OCR 時間 ÷ 片長 |
| --- | --- | --- | --- |
| 6 FPS | 63.8% | 68.0% | 1.74 |
| **3 FPS** | **62.0%** | **65.4%** | **0.87** |
| 2 FPS | 60.7% | 63.9% | 0.58 |
| 1 FPS | 56.5% | 58.4% | 0.29 |

- 規則：中級影片召回率達 6 FPS 的 95%，且 OCR 時間不超過片長，取最低採樣率。3 FPS 為 96.2%，2 FPS 為 94.1%。
- 中、難級影片有 13.7%、19.6% 的字幕停留不到 1 秒，因此舊設定 1 FPS 會漏掉較多句子。
- 2 FPS 以上，理論召回率已接近 100%，實測約 61–64%。此時召回率主要受 OCR 能否讀對影響。

### E3 時序去重：多群組 + 模糊比對，τ = 1 秒

| 方法 | F1 | 精確率 | 碎片率 |
| --- | --- | --- | --- |
| 不去重 | 20.8% | 12.5% | 9.67 |
| 逐影格比對（單一暫存器） | 38.9% | 27.9% | 5.13 |
| 雜湊表多群組，完全相同 | 64.6% | 55.1% | 1.89 |
| **多群組 + 模糊比對（相似度 ≥ 0.8）** | **72.2%** | **67.1%** | **1.47** |

表中 τ 皆為 1 秒。

- 各方法召回率都約 80%，差異在精確率：去重方法決定同一句會不會被切成多段。
- 模糊比對讓 OCR 讀錯一兩字的同一句也能合併。9 支影片全部比完全相同比對好。
- τ 從 1 秒增加到 3 秒，F1 只多 0.3–0.7 個百分點（不顯著），因此取 1 秒。

### E4 斷詞路線：Komoran

| 路線 | 詞彙 F1 | 每支影片耗時 |
| --- | --- | --- |
| Channel 1 Komoran | **67.9%** | 0.5 秒 |
| Channel 1 Mecab-ko | 66.0% | 0.5 秒 |
| Channel 1 Kkma | 64.6% | 1.0 秒 |
| Channel 1 Okt | 60.9% | 0.5 秒 |
| Channel 2 本地 LLM（Qwen2.5:7b） | 48.4% | 419 秒 |
| Channel 3 字典 + LLM 補查 | 67.3% | 20 秒 |

- Komoran F1 最高，耗時與 Mecab-ko、Okt 相當。
- Channel 3 品質與 Komoran 相當，耗時約 40 倍。Channel 2 F1 最低，耗時最長。
- 研究管線預設只跑 Channel 1；Channel 2、3 在 `/api/upload` 以 `include_channel2`、`include_channel3` 開啟。

### E5 端到端

以上設定從影片檔實際執行整條管線（3 FPS、CLAHE、模糊去重、Komoran），每支 300 秒片段：

| 難度 | 片段 F1 | 詞彙 F1 | 總耗時 ÷ 片長 |
| --- | --- | --- | --- |
| 易 | 82.8% | 73.8% | 0.87 |
| 中 | 71.0% | 71.7% | 0.86 |
| 難 | 60.2% | 58.0% | 0.95 |
| 全部 | 71.4% | 67.8% | 0.89 |

全部難度的處理時間都在片長以內（RTX 4060）。

## 適用範圍與使用建議

- **字幕難度**：字幕停留時間長、字體清楚的影片效果最好。字幕快速切換或有特效字體時，建議搭配原影片確認。
- **字幕位置**：學習模式的 OCR 讀取畫面下半部，對應一般字幕位置。字幕在其他位置時，使用研究管線讀取全畫面或指定區域。
- **學習模式的參數**：學習模式在 CPU 上執行，為了速度，OCR 預設每秒一張，斷詞使用 Mecab-ko（E4 中與 Komoran 差距不顯著）。
- **本機語音**：適合語音清楚的影片。背景音樂或多人同時說話時，建議對照原音確認。
- **Gemini**：介面與流程已完成並通過模擬測試，實際效果依使用者的金鑰與模型而定。
- **使用情境**：單機、個人使用。

## 專案結構

```
src/
  api/            FastAPI 路由、工作狀態、學習模式辨識、YouTube 匯入、單字語境
  frame_sampler/  影格取樣
  preprocessing/  灰階與 CLAHE
  ocr/            EasyOCR 與 GPU 偵測
  dedup/          時序去重
  nlp/            斷詞、字典查詢、LLM 通道
  export/         CSV 匯出
frontend/         網頁介面
scripts/          字典索引、環境檢查、各階段執行腳本
tests/            自動測試，約 200 項
experiments_v2/   E1–E5 實驗腳本、測試集清單與結果
presentation/     專題報告、文獻綜述
韩中字典xml/       國立國語院字典原始檔
```

## 測試

```powershell
.\.venv\Scripts\python.exe -m pytest tests
```

在繁體中文 Windows 上，先設定 `$env:PYTHONUTF8=1`，讓測試以 UTF-8 讀寫檔案。
