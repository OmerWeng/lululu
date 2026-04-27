# LINE 代購 Bot 部署說明

## 📁 檔案說明

| 檔案 | 說明 |
|------|------|
| `main.py` | FastAPI 主程式 |
| `requirements.txt` | Python 套件 |
| `render.yaml` | Render 部署設定 |

---

## 🚀 部署步驟

### Step 1：建立 LINE Bot

1. 前往 [LINE Developers](https://developers.line.biz/)
2. 建立 Provider → 建立 **Messaging API** Channel
3. 取得：
   - `Channel Secret`
   - `Channel Access Token`（Messaging API → Issue）
4. 關閉 **Auto-reply** 和 **Greeting messages**

### Step 2：部署到 Render

1. 把這個資料夾推到 GitHub repo
2. 前往 [render.com](https://render.com) → New Web Service
3. 連結你的 GitHub repo
4. 在 **Environment Variables** 填入：
   ```
   LINE_CHANNEL_ACCESS_TOKEN=你的token
   LINE_CHANNEL_SECRET=你的secret
   LINE_GROUP_ID=你的群組ID（見下方說明）
   ```
5. Deploy！

### Step 3：設定 Webhook

1. 複製 Render 給你的網址，例如：`https://linebot-daigou.onrender.com`
2. 到 LINE Developers → Messaging API → **Webhook URL** 填入：
   ```
   https://linebot-daigou.onrender.com/webhook
   ```
3. 點 **Verify** 確認成功

### Step 4：取得群組 ID

1. 把 Bot 加入群組並設為管理員
2. 在群組傳任意訊息
3. Render Log 會印出 `group_id: Cxxxxxxxx`
   （在 main.py 加一行 `print(event.source.group_id)` 來取得）
4. 把這個 ID 填入環境變數 `LINE_GROUP_ID`

---

## 📸 圖片處理說明

LINE 的訊息圖片不能直接用 URL 轉發到群組，有兩個方案：

### 方案 A（推薦）：用 Cloudinary 免費圖床

```bash
pip install cloudinary
```

```python
import cloudinary
import cloudinary.uploader

cloudinary.config(
    cloud_name="你的cloud_name",
    api_key="你的api_key",
    api_secret="你的api_secret"
)

# 上傳圖片
result = cloudinary.uploader.upload(image_bytes)
image_url = result["secure_url"]
```

然後用這個 `image_url` 傳給群組的 `ImageMessage`：
```python
ImageMessage(
    original_content_url=image_url,
    preview_image_url=image_url
)
```

### 方案 B（最簡單）：直接傳文字，不帶圖

先用純文字版本測試流程，確認 OK 再加圖片功能。

---

## 💬 操作流程

```
你 → Bot：傳圖片
Bot → 你：「請輸入商品名稱」
你 → Bot：「韓國防曬乳 SPF50」
Bot → 你：「請輸入售價」
你 → Bot：「350」
Bot → 你：預覽貼文 + 問確認
你 → Bot：「發送」
Bot → 群組：圖片 + 貼文 ✅
```

輸入「取消」可隨時中止流程。

---

## 📝 貼文格式

```
🆕 新商品上架！

🛍️ 【商品名稱】
💰 售價：NT$ 350（含代購費）
📩 請+1或私訊下單
```