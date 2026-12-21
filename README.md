# 注音 PDF

把現成的 PDF（兒童讀物、講義、文章）上傳，輸出**加上注音、重新排版好的 PDF**：每一頁整理成「圖在上、注音文字在下」的閱讀版。免註冊、免費。

> 狀態：開發中（本機可以跑；雲端部署與公開上線前的項目見 [CLAUDE.md](CLAUDE.md)）。

## 在本機執行

需要 Python 3.11。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8080
```

然後打開 http://127.0.0.1:8080 。

## 測試

```bash
.venv/bin/python -m pytest                      # 單元測試
.venv/bin/python scripts/run_quality_test.py    # 批次轉換 eval/ 並量破音字準確率
```

腳本與測試檔的分工、準確率的紀錄方式，請看 [CLAUDE.md](CLAUDE.md) 的「測試」一節。

## 目錄

| 路徑 | 內容 |
|---|---|
| `zhuyin/` | 轉換函式庫：抽取內容、排版、注音畫法、注音規則與詞表 |
| `app/` | FastAPI 服務 |
| `static/` | 單一頁面的前端 |
| `tests/` | 單元測試 |
| `eval/` | 原創的測試檔與答案表（開發集，可以公開）。最終驗證集不在 repo 裡 |
| `scripts/` | 品質評估與小工具 |

## 授權

本專案以 **AGPL-3.0** 授權（見 [LICENSE](LICENSE)），因為使用了 PyMuPDF（AGPL-3.0）。第三方元件與字型的授權見 [NOTICE](NOTICE)。

有版權的讀物（例如測試用的繪本）**不在這個 repo 裡**，也不能 commit；請放在 `test_pdfs/`（已被 `.gitignore` 擋掉）。
