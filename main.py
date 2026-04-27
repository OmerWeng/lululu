import os
import httpx
from fastapi import FastAPI, Request, Header, HTTPException
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    AsyncApiClient,
    AsyncMessagingApi,
    AsyncMessagingApiBlob,
    Configuration,
    ReplyMessageRequest,
    PushMessageRequest,
    TextMessage,
    ImageMessage,
    FlexMessage,
    FlexContainer,
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
)
import json

app = FastAPI()

# ── 設定 ──────────────────────────────────────────────
CHANNEL_ACCESS_TOKEN = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
CHANNEL_SECRET = os.environ["LINE_CHANNEL_SECRET"]
GROUP_ID = os.environ["LINE_GROUP_ID"]

configuration = Configuration(access_token=CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(CHANNEL_SECRET)

# ── 使用者狀態機 ──────────────────────────────────────
# state: "idle" | "waiting_name" | "waiting_price" | "waiting_confirm"
user_sessions: dict[str, dict] = {}

def get_session(user_id: str) -> dict:
    if user_id not in user_sessions:
        user_sessions[user_id] = {"state": "idle", "image_id": None, "name": None, "price": None}
    return user_sessions[user_id]

def reset_session(user_id: str):
    user_sessions[user_id] = {"state": "idle", "image_id": None, "name": None, "price": None}

# ── Webhook 入口 ──────────────────────────────────────
@app.post("/webhook")
async def webhook(
    request: Request,
    x_line_signature: str = Header(None),
):
    body = await request.body()
    try:
        handler.handle(body.decode("utf-8"), x_line_signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail="Invalid signature")
    return "OK"

# ── 處理圖片訊息 ──────────────────────────────────────
@handler.add(MessageEvent, message=ImageMessageContent)
def handle_image(event: MessageEvent):
    import asyncio
    asyncio.create_task(_handle_image_async(event))

async def _handle_image_async(event: MessageEvent):
    user_id = event.source.user_id
    session = get_session(user_id)

    session["image_id"] = event.message.id
    session["state"] = "waiting_name"

    async with AsyncApiClient(configuration) as api_client:
        api = AsyncMessagingApi(api_client)
        await api.reply_message(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text="📸 收到圖片！\n\n請輸入商品名稱：")],
            )
        )

# ── 處理文字訊息 ──────────────────────────────────────
@handler.add(MessageEvent, message=TextMessageContent)
def handle_text(event: MessageEvent):
    import asyncio
    asyncio.create_task(_handle_text_async(event))

async def _handle_text_async(event: MessageEvent):
    user_id = event.source.user_id
    session = get_session(user_id)
    text = event.message.text.strip()

    async with AsyncApiClient(configuration) as api_client:
        api = AsyncMessagingApi(api_client)

        # 取消指令
        if text in ["取消", "cancel", "Cancel"]:
            reset_session(user_id)
            await api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text="❌ 已取消，請重新傳送圖片開始。")],
                )
            )
            return

        # 等待商品名稱
        if session["state"] == "waiting_name":
            session["name"] = text
            session["state"] = "waiting_price"
            await api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text="💰 請輸入售價（數字即可，例如：350）：")],
                )
            )

        # 等待價格
        elif session["state"] == "waiting_price":
            if not text.replace(",", "").replace(".", "").isdigit():
                await api.reply_message(
                    ReplyMessageRequest(
                        reply_token=event.reply_token,
                        messages=[TextMessage(text="⚠️ 請輸入數字價格，例如：350")],
                    )
                )
                return

            session["price"] = text
            session["state"] = "waiting_confirm"

            preview = build_preview_text(session["name"], session["price"])
            await api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[
                        TextMessage(text=f"📋 預覽貼文：\n\n{preview}\n\n請回覆：\n✅ 發送\n❌ 取消"),
                    ],
                )
            )

        # 等待確認
        elif session["state"] == "waiting_confirm":
            if text in ["發送", "✅", "✅ 發送", "yes", "Yes"]:
                await push_to_group(api, session)
                reset_session(user_id)
                await api.reply_message(
                    ReplyMessageRequest(
                        reply_token=event.reply_token,
                        messages=[TextMessage(text="✅ 已成功發送到群組！")],
                    )
                )
            else:
                reset_session(user_id)
                await api.reply_message(
                    ReplyMessageRequest(
                        reply_token=event.reply_token,
                        messages=[TextMessage(text="❌ 已取消。請重新傳送圖片開始。")],
                    )
                )

        # idle 狀態收到文字
        else:
            await api.reply_message(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text="👋 請先傳送商品照片來開始上架流程！")],
                )
            )

# ── 組合預覽文字 ──────────────────────────────────────
def build_preview_text(name: str, price: str) -> str:
    return (
        f"🛍️ 【{name}】\n"
        f"💰 售價：NT$ {price}（含代購費）\n"
        f"📩 請+1或私訊下單"
    )

# ── 推送到群組 ────────────────────────────────────────
async def push_to_group(api: AsyncMessagingApi, session: dict):
    post_text = build_preview_text(session["name"], session["price"])

    # 先取得圖片的實際 URL（使用 LINE 的 content API）
    image_url = f"https://api-data.line.me/v2/bot/message/{session['image_id']}/content"

    # 發送圖片 + 文字到群組
    await api.push_message(
        PushMessageRequest(
            to=GROUP_ID,
            messages=[
                # LINE 不支援直接轉發原始圖片到群組
                # 改用 original content URL 方式，需要先上傳到自己的圖床
                # 這裡先發文字，圖片另外處理（見下方說明）
                TextMessage(text=f"🆕 新商品上架！\n\n{post_text}"),
            ],
        )
    )

    # 下載並重新上傳圖片（因為 LINE message content 無法直接被群組顯示）
    await push_image_to_group(api, session["image_id"])

async def push_image_to_group(api: AsyncMessagingApi, message_id: str):
    """
    LINE 的 message content 不能直接當 imageUrl 使用。
    這裡示範用 LINE 自己的 blob API 下載後，
    若你有圖床（如 Cloudinary、Imgur），可上傳後取得公開 URL。
    
    簡單方案：把圖片存到本地暫存，再用 multipart 上傳到免費圖床。
    """
    async with AsyncApiClient(configuration) as api_client:
        blob_api = AsyncMessagingApiBlob(api_client)
        content = await blob_api.get_message_content(message_id)
        # content 是 bytes，可上傳到 Cloudinary 或其他圖床
        # 這裡先跳過，實際實作見 README


# ── 健康檢查 ──────────────────────────────────────────
@app.get("/")
def health():
    return {"status": "ok", "message": "LINE Bot is running 🚀"}