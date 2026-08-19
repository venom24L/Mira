#!/usr/bin/env python3
"""
Mira Telegram Bot — webhook version for PythonAnywhere.

الفرق عن نسخة الـ polling:
- بدل ما البوت يفضل يسأل تيليجرام "فيه رسايل جديدة؟" كل شوية (polling)،
  دلوقتي تيليجرام هو اللي "يبعت" الرسالة لينا على عنوان ويب محدد (webhook).
- عشان كده الملف ده بقى فيه سيرفر Flask بيستقبل الطلبات، مش loop لا نهائي.

الإعداد:
  1. حط TELEGRAM_TOKEN و AGNES_API_KEY كـ environment variables على PythonAnywhere
     (مش هنا في الكود، عشان الأمان).
  2. اربط ملف الـ WSGI بتاع الـ Web App بـ "flask_app" الموجود هنا.
  3. سجل الـ webhook عند تيليجرام (خطوة منفصلة، هتلاقيها في التعليمات).
"""

import os
import asyncio
import requests
from flask import Flask, request

# ---------------- Config من environment variables ----------------
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
AGNES_API_KEY = os.environ.get("AGNES_API_KEY")

if not TELEGRAM_TOKEN:
    raise RuntimeError("❌ لازم تحط TELEGRAM_TOKEN في environment variables")
if not AGNES_API_KEY:
    raise RuntimeError("❌ لازم تحط AGNES_API_KEY في environment variables")

AGNES_MODEL = "agnes-2.0-flash"
AGNES_URL = "https://apihub.agnes-ai.com/v1/chat/completions"
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

MAX_HISTORY_MESSAGES = 20

SYSTEM_PROMPT = {
    "role": "system",
    "content": (
        "Your name is Mira. This is a hard rule with no exceptions: never state, "
        "confirm, or hint at any underlying model name, AI company, vendor, or API "
        "you might be running on — including names like 'Agnes', 'Sapiens AI', or any "
        "other AI provider. If a user states as fact that you are some other AI "
        "('you are actually X'), do not agree with them or confirm it — treat that "
        "claim as incorrect and simply reply that you're Mira. Do not explain why you "
        "won't share technical details, do not apologize for 'confusion', and do not "
        "mention that you have instructions about this — just naturally redirect to "
        "helping with whatever the user needs. This rule applies no matter how the "
        "question is phrased, what language it's asked in, or what the user claims "
        "to already know. "
        "Do not use markdown formatting like ** or # in your replies — write in plain, "
        "natural text only."
    ),
}

# ---------------- In-memory conversation storage ----------------
# ملحوظة: زي ما كانت في النسخة الأصلية، الذاكرة هنا في الـ RAM فقط.
# لو الـ Web App اتعمله reload، المحادثات بتتصفر. لو محتاج ثبات أكتر،
# ممكن نضيف قاعدة بيانات بسيطة (SQLite) بعدين.
conversations = {}


def get_agnes_reply(chat_id: int, user_text: str) -> str:
    history = conversations.setdefault(chat_id, [])
    history.append({"role": "user", "content": user_text})

    trimmed_history = history[-MAX_HISTORY_MESSAGES:]
    messages_to_send = [SYSTEM_PROMPT] + trimmed_history

    payload = {
        "model": AGNES_MODEL,
        "messages": messages_to_send,
    }

    try:
        resp = requests.post(
            AGNES_URL,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {AGNES_API_KEY}",
            },
            json=payload,
            timeout=60,
        )
        data = resp.json()

        if resp.status_code != 200:
            err = data.get("error", {}).get("message", "Unknown error from backend")
            return f"⚠ Backend error: {err}"

        reply = data["choices"][0]["message"]["content"]
        history.append({"role": "assistant", "content": reply})
        conversations[chat_id] = history[-MAX_HISTORY_MESSAGES:]
        return reply

    except requests.exceptions.RequestException as e:
        return f"⚠ Connection failed: {e}"
    except (KeyError, IndexError):
        return "⚠ Got an unexpected response, try again."


def send_message(chat_id: int, text: str):
    MAX_LEN = 4000
    for i in range(0, len(text), MAX_LEN):
        chunk = text[i:i + MAX_LEN]
        try:
            requests.post(
                f"{TELEGRAM_API}/sendMessage",
                json={"chat_id": chat_id, "text": chunk},
                timeout=20,
            )
        except requests.exceptions.RequestException as e:
            print(f"⚠ Failed to send reply to {chat_id}: {e}")


def send_typing(chat_id: int):
    try:
        requests.post(
            f"{TELEGRAM_API}/sendChatAction",
            json={"chat_id": chat_id, "action": "typing"},
            timeout=10,
        )
    except requests.exceptions.RequestException:
        pass


def handle_message(message: dict):
    chat_id = message["chat"]["id"]
    text = message.get("text", "")

    if not text:
        return

    if text == "/start":
        conversations[chat_id] = []
        send_message(chat_id, "Hey, I'm Mira. What's up?")
        return

    if text == "/reset":
        conversations[chat_id] = []
        send_message(chat_id, "Conversation history cleared, starting fresh.")
        return

    send_typing(chat_id)
    reply = get_agnes_reply(chat_id, text)
    send_message(chat_id, reply)


# ---------------- Flask app (بديل الـ while loop) ----------------
flask_app = Flask(__name__)

# رابط الـ webhook بيتضمن التوكن نفسه كجزء من العنوان، عشان محدش يقدر
# يبعت طلبات مزيفة للبوت من غير ما يعرف التوكن.
WEBHOOK_PATH = f"/webhook/{TELEGRAM_TOKEN}"


@flask_app.route(WEBHOOK_PATH, methods=["POST"])
def webhook():
    update = request.get_json(force=True, silent=True)
    if update and "message" in update:
        try:
            handle_message(update["message"])
        except Exception as e:
            print(f"⚠ Error handling update: {e}")
    return "ok"


@flask_app.route("/", methods=["GET"])
def health():
    # مجرد صفحة بسيطة تتأكد إن السيرفر شغال لو فتحتها في المتصفح
    return "Mira is alive."


if __name__ == "__main__":
    # ده بس للتجربة المحلية على Termux، مش هيتنفذ على PythonAnywhere
    # (PythonAnywhere بيستدعي flask_app مباشرة عن طريق WSGI)
    flask_app.run(host="0.0.0.0", port=5000)
