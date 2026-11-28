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

研究管線在 `/api/upload` 不指定辨識方式時執行；各階段也可用 `scripts/run_phase*.py` 單獨執行。預設讀取全畫面，可在 `config/settings.py` 的 `ROI_OVERRIDES` 為特定影片指定裁切區域。

```mermaid
flowchart LR
    A["影格取樣<br/>OpenCV，預設 1 fps"] --> B["灰階 + CLAHE<br/>對比強化"]
    B --> C["EasyOCR<br/>GPU 優先"]
    C --> D["時序去重<br/>生命週期狀態機"]
    D --> E["斷詞 + 字典比對<br/>Channel 1 / 2 / 3"]
    E --> F["CSV 匯出"]
```

以下決策都以實驗數據或素材特性判定。原始數據在 `presentation/`。

### 1. 對比強化用 CLAHE，不用二值化

影片字幕常有外框、陰影與漸層。二值化容易讓筆畫斷裂，而 EasyOCR 是深度學習模型，適合保留灰階細節的輸入。因此採用灰階加 CLAHE（限制對比的自適應直方圖均衡）。

### 2. 去雜訊：建議關閉

事先訂下規則：辨識增益低於 15% 就不採用。以 619 張影格的影片測試：

| 項目 | 開啟 | 關閉 |
| --- | --- | --- |
| 前處理時間 | 122.82 秒 | 11.85 秒 |
| OCR 平均信心分數 | 0.870 | 0.853 |

增益 2.0%，未達門檻，耗時約 10.4 倍。執行時建議設定 `denoise=false`。

### 3. 時序去重：每個字幕各自追蹤

同一句字幕會停留很多影格，需要合併成一筆。畫面上同時有多個字幕時，逐影格比對會把同一個詞切成碎片。

```mermaid
flowchart TD
    I["OCR 結果<br/>文字、時間"] --> Q{"這段文字<br/>已在追蹤中？"}
    Q -->|"是，且間隔 ≤ 1.5 秒"| E["延長結束時間"]
    Q -->|"否，或間隔 > 1.5 秒"| N["結束舊紀錄<br/>開始新紀錄"]
```

改為用雜湊表替每段文字各自記錄起訖時間，並以 1.5 秒時間窗容許 OCR 偶爾漏讀。

- 測試案例：13 秒內原本產生 43 筆零秒紀錄，合併後為 1 筆。
- 全片：輸出從 2,443 筆降到 225 筆，壓縮率從 4.9% 提升到 91.2%。

### 4. 斷詞：選用本地斷詞器，不用 LLM

以 10 支影片與 2 支長片（12.2 分鐘、18.7 分鐘）比較三條路線：

| 通道 | 做法 | 結果 |
| --- | --- | --- |
| Channel 1 | 本地斷詞器 + 字典 | Komoran 字典命中率 86.4%，Okt 76.1%；純 CPU，約 10 到 40 秒 |
| Channel 2 | 本地 LLM（Qwen2.5:7b） | 18.7 分鐘影片耗時 43.5 分鐘 |
| Channel 3 | 字典 + LLM 補足生詞 | 多花約 8 倍時間，命中率提高 0.2% 到 0.5% |

結論：採用 Channel 1。它不使用 GPU，也不會和 OCR 爭用顯示記憶體。

「字典命中率」指斷出的詞能在字典中找到的比例。學習模式使用 Mecab-ko 斷詞，研究管線可同時比較 Okt、Komoran、Kkma、Mecab-ko。

## 適用範圍與使用建議

- **字幕位置**：學習模式的 OCR 讀取畫面下半部，對應一般字幕位置。字幕在其他位置時，可使用研究管線讀取全畫面或指定區域。
- **本機語音**：適合語音清楚的影片。背景音樂或多人同時說話時，建議對照原音確認。
- **Gemini**：介面與流程已完成並通過模擬測試，實際效果依使用者的金鑰與模型而定。
- **評估方式**：目前以字典命中率與處理時間評估。以人工標註字幕計算辨識正確率，列為後續工作。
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
presentation/     專題報告、文獻綜述、實驗數據
韩中字典xml/       國立國語院字典原始檔
```

## 測試

```powershell
.\.venv\Scripts\python.exe -m pytest tests
```

在繁體中文 Windows 上，先設定 `$env:PYTHONUTF8=1`，讓測試以 UTF-8 讀寫檔案。
