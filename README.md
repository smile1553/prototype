# CineMatch prototype

這是一個使用 **Flask + 單頁 HTML** 的原型服務，提供電影、影集與遊戲的搜尋、分類瀏覽、抽卡推薦與收藏等功能。資料來源整合 TMDb、Steam，並串接 Trakt / JustWatch 熱門資訊，再透過本地快取與使用者偏好做初步個人化。

## 主要功能

- 首頁進入電影或遊戲，再選擇類別（恐怖、浪漫…）載入熱門清單。
- 抽卡模式：隨機抽出未看過的熱門作品，並可直接收藏。
- 詳情頁可觀看完整介紹、AI 摘要（目前暫停中）、評論情緒分析與收藏狀態。
- 全域搜尋：用作品名稱在電影/影集/遊戲資料庫中快速查找。
- 收藏彈窗：登入後可手動收藏/取消收藏，並以「電影/影集」與「遊戲」分頁呈現。
- 帳號系統（儲存在 `users.json`）與偏好統計（儲存在 `user_preferences.json`），用來同步收藏與協同過濾。

## 專案結構

```
app.py           Flask 後端、API 與資料整合邏輯
CineMatch.html   前端單頁介面與所有互動腳本
README.md        使用說明 (本檔)
hot_cache.json   熱門資料快取（自動產生，可刪除）
config.json*     API 金鑰與環境設定（自行建立）
user_preferences.json* 使用者偏好資料
users.json*      帳號資料
```

> `*.json` 檔已被加入 `.gitignore`，需自行建立。

## 環境需求

- Python 3.10+
- 安裝套件：`pip install flask requests numpy`

## 建立 `config.json`

```json
{
  "TMDB_API_KEY": "<你的 TMDb Key>",
  "STEAM_LANGUAGE": "zh-TW",
  "STEAM_COUNTRY": "TW",
  "TMDB_LANGUAGE": "zh-TW",
  "TMDB_REGION": "TW",
  "TRAKT_CLIENT_ID": "<可選，Trakt API Client ID>",
  "LOCAL_LLM_BASE_URL": "",
  "LOCAL_LLM_MODEL": "",
  "HOT_CACHE_TTL": 1800,
  "HOT_CACHE_LIMIT": 60
}
```

- `TRAKT_CLIENT_ID` 用於取得 Trakt trending 熱門列表，若未提供則回退到 TMDb。
- `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL` 可用於自架 LLM 摘要或情緒分析；目前摘要顯示「努力開發中...」。

## 執行方式

```bash
python app.py
```

伺服器預設開在 `http://127.0.0.1:5000/`，首頁會載入 `CineMatch.html`。

## 帳號 / 偏好檔案

- `users.json`：由 `/api/auth/register` 自動新增，儲存帳號與密碼雜湊。
- `user_preferences.json`：儲存偏好、收藏、看過的項目等資料。若不存在會建立示例使用者。
- `hot_cache.json`：熱門資料快取（可刪除並由程式重新生成）。

## 常見操作

- **登入/註冊**：點右上角頭像 → 登入或註冊新帳號。註冊成功會自動登入。
- **收藏**：卡片上的愛心或詳情頁的愛心按鈕，可收藏/取消收藏。
- **查看收藏**：頭像選單 → 「我的收藏」，切換頁籤查看電影/影集或遊戲收藏。
- **抽卡**：導覽列「每日抽卡」按鈕，每日可抽固定次數，抽到的內容自動記入「已看過」以避免重覆。

## 注意事項

- 所有 `.json` 檔案僅儲存在本機；若要重置資料，可刪除對應檔案。
- 由於 `.json` 檔已被 `.gitignore` 排除，請自行備份/管理。
- `hot_cache.json` 會定期更新熱門資料，若 API Key 無效或網路不通，系統會以 TMDb/Steam fallback 取代。

## 授權

此原型僅供內部測試與開發使用，請勿拿去做商業部署。
