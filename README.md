# 冰箱食材與餐食規劃助手

## 指定作業 4 期末專案

使用者在網頁登錄食材與偏好，再規劃 1～2 人的一餐。期末版保存常用的排除、優先食材，並把它們帶入新一輪的網頁規劃。使用者可調整當餐條件。系統保留作業 2 的可查詢食譜、採買清單與確認扣庫存，以及作業 3 的一次缺料重選。

- [期末專案規劃](docs/final/project-plan.pdf)
- [期末技術報告](docs/final/technical-report.pdf)
- [期末自我評估](docs/final/self-evaluation.pdf)
- [20 個驗收案例](data/final_cases.json)、[逐案結果與原始追蹤](docs/evidence/final-acceptance.json)、[單元與網頁測試](docs/evidence/final-unit-ui.txt)、[容器實跑](docs/evidence/final-podman.json)

### 系統需求與建置

正式網頁需要 Podman。Windows 另需 WSL 2 與 Podman machine，Linux 可直接使用 Podman。初次建置須能下載 Python 3.11 映像與 `requirements.txt` 的 Streamlit 1.51.0。真實模型模式另需 Ollama 及 `qwen3:1.7b`，服務獨立於專案容器。已安裝 Podman machine 時可跳過初始化。

```powershell
podman machine init
podman machine start
podman build -t fridge-agent:final -f Containerfile .
podman run -d --name fridge-agent-final -p 127.0.0.1:8502:8501 -v fridge-final-data:/app/data -e OLLAMA_HOST=http://host.containers.internal:11434 -e OLLAMA_MODEL=qwen3:1.7b fridge-agent:final
```

Linux 執行上面最後兩行即可。開啟 `http://127.0.0.1:8502` 後，依序使用「冰箱庫存」「食材偏好」「餐食規劃」。可先選「離線規則」操作。功能驗收若使用 Ollama 模式，先在主機執行 `ollama pull qwen3:1.7b`，確認主機、容器均能連到模型服務。Windows 若遇到橋接或 cgroup 問題，使用下方「Windows 上 Podman 連線不通時」的設定，將標籤改為 `fridge-agent:final`，資料卷改為 `fridge-final-data`，連接埠改為 `127.0.0.1:8502:8501`。同名容器已存在時，使用 `podman start fridge-agent-final` 恢復。不同版本可用不同容器名和主機埠並存。

| 變數 | 用途 | 期末部署值 |
|---|---|---|
| `FRIDGE_DB` | SQLite 檔案位置 | 容器預設 `/app/data/fridge.sqlite3`，庫存與偏好放在具名資料卷 |
| `OLLAMA_HOST` | 模型服務 URL | 容器可達的端點，Windows WSL 轉接通常為 `http://<WSL_IP>:11435` |
| `OLLAMA_MODEL` | 可呼叫工具的模型 | 實測 `qwen3:1.7b`，容器啟動時明確指定 |

### 驗收指令與預期結果

```powershell
podman run --rm fridge-agent:final python -m unittest discover -s tests -v
podman run --rm fridge-agent:final python -m fridge.final_eval --output /tmp/final-offline.json
podman exec fridge-agent-final python -m fridge.final_eval --ollama --output /tmp/final-acceptance.json
podman cp fridge-agent-final:/tmp/final-acceptance.json ./final-acceptance.json
```

離線驗收預期執行 15 案，另將 5 個真實模型案例標為 `SKIP`。連上 Ollama 後可執行完整 20 案。驗收使用臨時資料庫，不會改動容器掛載的庫存。用 `python -X utf8 -m fridge.demo` 可先看獨立的短展示，S01 應回傳兩人份豆腐炒蛋與蒜炒高麗菜，預估 18 分鐘。

命令列可用 `python -X utf8 -m fridge set-preferences --exclude 青花菜 --priority 板豆腐` 登錄偏好，食材必須使用 `python -X utf8 -m fridge ingredients` 列出的名稱。要套用時執行 `python -X utf8 -m fridge plan --saved-preferences`。同一欄位如另傳入 `--exclude` 或 `--priority`，明確傳入的內容優先。沒提供 `--saved-preferences` 時以單次輸入為準。

### 除錯與資料維護

- 網頁連不上時，以 `podman ps -a` 與 `podman logs fridge-agent-final` 確認容器，並檢查 8502 是否已被使用。健康檢查為 `http://127.0.0.1:8502/_stcore/health`，成功應回傳 `ok`。
- 模型連線錯誤時，從主機測試 Ollama `/api/version`，再用相同容器設定測試容器是否能連到端點。`404` 時用 `ollama list` 確認模型標籤。模型服務暫時不可用時，可在規劃模式選擇離線規則。
- 產生菜單後若更新過庫存，必須重新規劃才能確認扣除。備份資料時先停止容器，再依 Podman 環境備份整個 `fridge-final-data` 資料卷。

#### WSL 網卡連線逾時時的期末驗收配置

若 Windows 能連 Ollama 但 WSL 虛擬網卡連線逾時，可使用只在 WSL 回環地址監聽的本機程序轉接。需要 WSL 內的 `python3`、Windows 的 `python.exe`、WSL Interop 已啟用及 Windows Ollama 服務已啟動。第一個 PowerShell 視窗在專案根目錄執行以下指令並保持開啟。

```powershell
$windowsPython = (Get-Command python.exe).Source.Replace('\', '/')
$wslPython = (wsl.exe -d podman-machine-default -u user --exec wslpath -a -u $windowsPython).Trim()
wsl.exe -d podman-machine-default -u user --cd $pwd.Path --exec python3 scripts/ollama_wsl_relay.py 127.0.0.1 --windows-python $wslPython
```

在第二個 PowerShell 視窗，用 WSL 內的 Podman 建置及啟動。下例的 `--network host` 使容器可存取 WSL 回環服務，網頁亦明確綁定回環地址。資料卷名沿用 `fridge-final-data`。

```powershell
function Invoke-FridgePodman { wsl.exe -d podman-machine-default -u user --cd $pwd.Path -- /usr/bin/podman @args }
Invoke-FridgePodman build --isolation chroot -t fridge-agent:final -f Containerfile .
Invoke-FridgePodman run -d --cgroups=disabled --network host --name fridge-agent-final -v fridge-final-data:/app/data -e OLLAMA_HOST=http://127.0.0.1:11435 -e OLLAMA_MODEL=qwen3:1.7b fridge-agent:final streamlit run app.py --server.address=127.0.0.1 --server.port=8502 --server.headless=true --browser.gatherUsageStats=false
Invoke-FridgePodman exec fridge-agent-final python -m fridge.final_eval --ollama --output /tmp/final-acceptance.json
Invoke-FridgePodman cp fridge-agent-final:/tmp/final-acceptance.json ./final-acceptance.json
```

## 指定作業 3 功能強化與實驗

作業 3 加入一次有上限的缺料重選。當使用者禁止採買、首選菜單缺料且原候選內另有食材齊全的組合，Agent 依原排序挑出第一組可行菜單，並用同一份庫存快照再驗證一次。重選不再呼叫 Ollama。無可行方案、允許採買，以及模型回傳格式錯誤時，沿用原本的處置。

- [實驗設計、結果與限制](docs/assignment-3.md)
- [20 個固定測試案例](data/assignment3_cases.json)
- [受控重播逐次紀錄](docs/evidence/assignment3-replay.json)與[真實 Ollama 逐次紀錄](docs/evidence/assignment3-live.json)

改進前使用同一份程式的 `repair_shortages=False`，改進後使用預設的 `True`。下列指令會各跑 20 案、3 輪，每版 60 次。兩版均採各自的獨立 SQLite，測試不會修改平常的庫存。第一次使用 Podman 或 Windows WSL 時，請參照後面的作業 2 部署指令及 Windows 相容設定。建置映像時將標籤改為 `fridge-agent:hw3` 即可。

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 -m fridge.experiment --output runtime/assignment3-replay.json
$env:OLLAMA_MODEL = 'qwen3:1.7b'
python -X utf8 -m fridge.experiment --ollama --output runtime/assignment3-live.json
```

若要在容器跑真實模型，請讓 `OLLAMA_HOST` 指向容器能連到的 Ollama 端點，執行同樣的 `python -m fridge.experiment --ollama`，並提供 `--output` 路徑。Windows + WSL 實測使用 `build --isolation chroot` 與 `run --cgroups=disabled`，詳細連線設定見下方的 WSL 節。

## 指定作業 2 專案與部署說明

AI Agent 課程指定作業 2。使用者登錄食材庫存，指定人數、道數、時間上限及排除或優先食材。Agent 用工具查詢庫存及食譜，檢查整份菜單的食材總量與時間，再提供菜單、缺料或無解原因。料理完成後，使用者可確認依菜單列出的用量扣除庫存。

## 快速展示

在本資料夾開啟 PowerShell。只需 Python 3.11 以上，不須安裝套件或下載模型。

```powershell
python -X utf8 -m fridge.demo --output runtime/demo-run.json
python -X utf8 -m unittest discover -s tests -v
```

第一個指令以獨立的測試庫存執行五個案例。預期看到 `S01 PASS`、`F01 PASS`、`F02 PASS`、`S02 PASS`、`F03 PASS`。已實際產生的完整輸入、工具紀錄、輸出與扣庫存結果見 [離線執行紀錄](docs/evidence/offline-run.json)。工具介面、案例原因與處置見[作業 2 說明](docs/assignment-2.md)。

## 使用自己的庫存

`set` 輸入的是現有總量。各食材單位由目錄固定，數量為 0 表示移除。以下使用獨立的示範資料庫，兩種介面也可用 `FRIDGE_DB` 指向相同檔案。

```powershell
$env:FRIDGE_DB = 'runtime/manual-demo.sqlite3'
python -X utf8 -m fridge ingredients
python -X utf8 -m fridge set 雞蛋 4
python -X utf8 -m fridge set 板豆腐 300
python -X utf8 -m fridge set 高麗菜 400
python -X utf8 -m fridge set 蒜頭 20
python -X utf8 -m fridge set 食用油 30
python -X utf8 -m fridge set 鹽 10
python -X utf8 -m fridge plan --servings 2 --dishes 2 --minutes 20 --priority 板豆腐
```

預期回傳 `ready`、豆腐炒蛋與蒜炒高麗菜、18 分鐘，以及 `meal_id`。要測試扣庫存，料理完成後以輸出的 `meal_id` 取代下例中的 `MEAL_ID`。重送同一個 ID 會回報 `already_confirmed`。

```powershell
python -X utf8 -m fridge confirm MEAL_ID
python -X utf8 -m fridge inventory
Remove-Item Env:\FRIDGE_DB
```

`--exclude` 和 `--priority` 可各自重複指定。加上 `--shopping` 可輸出採買清單。規則模式根據缺料種類數、可使用的優先食材和時間排序。Ollama 模式透過 `--ollama` 啟用，也可用 `--preference '口味清淡'` 影響候選菜單選擇。時間、排除食材和採買設定請使用明確欄位，因為程式會直接驗證這些條件。文字偏好僅供模型排序參考。

## Podman 部署

依課程規定，應用程式、Agent、工具及 SQLite 在 Podman 容器內運作。Windows 先依 [Podman 安裝說明](https://podman.io/docs/installation) 安裝並啟動 Podman machine。第一次使用才需要 `podman machine init`，既有 machine 可直接啟動或略過已完成的步驟。

```powershell
podman machine init
podman machine start
podman info
podman build -t fridge-agent:hw2 -f Containerfile .
podman run --rm -p 127.0.0.1:8501:8501 -v fridge-data:/app/data -e OLLAMA_HOST=http://host.containers.internal:11434 fridge-agent:hw2
```

開啟 [本機操作介面](http://127.0.0.1:8501)，先在「冰箱庫存」登錄食材，再到「餐食規劃」。資料存於 `fridge-data` 具名 volume，停止或重建容器時保留。首次瀏覽可選「離線規則」，不必先準備 Ollama。容器內可重跑以下檢查與展示。

```powershell
podman run --rm fridge-agent:hw2 python -m unittest discover -s tests -v
podman run --rm fridge-agent:hw2 python -m fridge.demo
```

### 真實 Ollama 模式

在 Windows 主機依 [Ollama 安裝說明](https://docs.ollama.com/windows) 啟動 Ollama 並下載模型。模型服務獨立於應用容器。若主機已有版本可先以 `ollama list` 確認。

```powershell
ollama pull qwen3:8b
ollama list
python -X utf8 -m fridge.demo --ollama --output runtime/ollama-run.json
```

容器使用 `OLLAMA_HOST` 連到可達的 Ollama 服務。容器預設範例使用 `host.containers.internal`。若主機只能從自己的回環位址連線，請先在容器內測試下列查詢，再按主機網路環境配置可供 Podman 存取的服務位址。若已另外配置 `OLLAMA_MODEL`，請將對應模型預先下載。

```powershell
podman run --rm -e OLLAMA_HOST=http://host.containers.internal:11434 fridge-agent:hw2 python -c "from urllib.request import urlopen; print(urlopen('http://host.containers.internal:11434/api/tags', timeout=5).read().decode())"
podman run --rm -e OLLAMA_HOST=http://host.containers.internal:11434 fridge-agent:hw2 python -m fridge.demo --ollama
```

`demo --ollama` 只把成功主案例 `S01` 交給真實模型，其餘保留離線以重現案例。實機若回報連線錯誤，先確認端點與模型已下載。若回報工具呼叫無效，確認模型支援工具呼叫，並查閱程式輸出的 `Error` 與 `Result`。模型選擇不保證與離線排序相同，驗證以食譜 ID、時間及庫存為準。API 參考 [Ollama Chat](https://docs.ollama.com/api/chat) 與 [Tool calling](https://docs.ollama.com/capabilities/tool-calling)。

### Windows 上 Podman 連線不通時

若 Windows 的 Podman 指令無法連到已建立的 `podman-machine-default`，可直接從 PowerShell 指定該 WSL 環境。下例使用本機相容設定，適用於建置時顯示 `cgroup/devices` 錯誤的情況：

```powershell
function Invoke-FridgePodman { wsl.exe -d podman-machine-default -u user --cd $pwd.Path -- /usr/bin/podman @args }
Invoke-FridgePodman build --isolation chroot -t fridge-agent:hw2 -f Containerfile .
Invoke-FridgePodman run --cgroups=disabled --rm fridge-agent:hw2 python -m unittest discover -s tests -v
```

如果 WSL 也無法使用 `host.containers.internal` 連線至 Ollama，在 PowerShell 查詢 WSL 預設閘道，將下方 `<WSL_IP>` 換成 `default via` 後的 Windows WSL 虛擬網卡 IPv4 位址。在另一個 PowerShell 視窗啟動轉接並保持開啟。它僅綁定指定虛擬網卡的 11435 埠，將模型查詢與對話轉交給 Windows 的本機 Ollama。

```powershell
wsl.exe -d podman-machine-default -u user -- ip -4 route show default
python -X utf8 scripts/ollama_wsl_relay.py <WSL_IP>
```

在原視窗使用以下方式啟動網頁。以下採用已實機驗證的 `qwen3:1.7b`，先以 `ollama pull qwen3:1.7b` 下載。已有 8B 模型的環境可把 `OLLAMA_MODEL` 改為 `qwen3:8b`。同名網頁容器若仍在執行，請先停止它。具名 volume 會保留資料。

```powershell
Invoke-FridgePodman run --cgroups=disabled -d --name fridge-agent-hw2 -p 127.0.0.1:8501:8501 -v fridge-data:/app/data -e OLLAMA_HOST=http://<WSL_IP>:11435 -e OLLAMA_MODEL=qwen3:1.7b fridge-agent:hw2
Invoke-FridgePodman exec fridge-agent-hw2 python -m fridge.demo --ollama
```

### 直接在本機開網頁

此方式便於開發。課程的部署驗證使用前述 Podman 指令。

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address=127.0.0.1 --browser.gatherUsageStats=false
```

## 交付與執行範圍

- `fridge/` 是可共用的 Agent、工具、資料庫及命令列介面。`app.py` 是 Streamlit 介面。
- `data/recipes.json` 有 30 道一人份食譜。`data/demo_cases.json` 是展示用庫存與規劃案例。
- `tests/` 包含 6 項自動測試。`docs/` 包含工具定義、作業說明與測試證據。
- 本版接受 1～2 人、單餐、最多兩道菜。採用固定目錄、手動登錄及明確的菜單確認。菜單時間為順序料理的估計值。
- 採買清單、兩道菜總量驗證及確認扣庫存在本版可用。作業 3 可針對模型選到缺料菜單時加入自動重選，與目前的一次選擇流程比較。
- 2026 年 11 月 22 日已在 Windows／Python 3.12.2 實跑命令列和 [Streamlit 操作測試](docs/evidence/streamlit-run.json)。
- [Podman 5.8.10 執行紀錄](docs/evidence/podman-run.json)確認映像建置成功、6 項測試和 5 個離線展示案例通過，且 Windows 本機瀏覽器端點的健康檢查為 `ok`。
- [容器內的 Ollama 執行紀錄](docs/evidence/ollama-podman-run.json)使用 Windows 上的 Ollama 0.40.16 與 `qwen3:1.7b`，成功完成 S01 工具呼叫，產出豆腐炒蛋、蒜炒高麗菜及 18 分鐘的預估時間。因本機可用記憶體有限，實機驗證使用這個輕量版本。8B 是程式預設選項，沒有列入此次驗收結果。
