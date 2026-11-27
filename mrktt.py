import json
import os
import re
import time
import urllib.parse
import urllib.request

TOKEN = os.getenv("8723956141:AAHyMGZPxbXhtfZgnBhE5oba4OtzGCohKTM", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}/"

# In-memory demo state. It resets when the process restarts.
users = {}
offers = {}
next_offer_id = 1


def api(method, data=None):
    payload = urllib.parse.urlencode({
        k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list, bool)) else str(v)
        for k, v in (data or {}).items()
    }).encode()
    req = urllib.request.Request(API + method, data=payload)
    with urllib.request.urlopen(req, timeout=35) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]


def send(chat_id, text, keyboard=None, preview=True):
    data = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": not preview,
    }
    if keyboard:
        data["reply_markup"] = {"inline_keyboard": keyboard}
    return api("sendMessage", data)


def edit(chat_id, message_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if keyboard is not None:
        data["reply_markup"] = {"inline_keyboard": keyboard}
    return api("editMessageText", data)


def answer_callback(callback_id, text=""):
    api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})


def main_menu(chat_id):
    send(
        chat_id,
        "JojoMarket\n\n"
        "Create an offer for a Telegram gift.\n"
        "Choose an action below:",
        [[{"text": "Create offer", "callback_data": "create"}]],
        preview=False,
    )


def offer_card(offer):
    currency = "Stars" if offer["currency"] == "stars" else "TON"
    return (
        "NEW OFFER\n\n"
        f"Gift: {offer['gift']}\n"
        f"Recipient: @{offer['recipient']}\n"
        f"Price: {offer['amount']} {currency}\n\n"
        "Status: Pending\n\n"
        "Visual demo only. No payment or gift transfer is performed."
    )


def start_offer(chat_id):
    users[chat_id] = {"step": "gift"}
    send(
        chat_id,
        "Create offer\n\n"
        "Send the link to the Telegram gift:",
        [[{"text": "Cancel", "callback_data": "cancel"}]],
        preview=False,
    )


def handle_text(message):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()

    if text.startswith("/start"):
        main_menu(chat_id)
        return

    if text.startswith("/cancel"):
        users.pop(chat_id, None)
        send(chat_id, "Creation cancelled.", [[{"text": "Create offer", "callback_data": "create"}]], False)
        return

    state = users.get(chat_id)
    if not state:
        send(chat_id, "Use /start to open JojoMarket.")
        return

    if state["step"] == "gift":
        if not re.fullmatch(r"https?://t\.me/\S+", text):
            send(chat_id, "Please send a valid Telegram link starting with https://t.me/")
            return
        state["gift"] = text
        state["step"] = "recipient"
        send(chat_id, "Enter the recipient's username (without @):", preview=False)
        return

    if state["step"] == "recipient":
        username = text.lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            send(chat_id, "That username doesn't look valid. Try again without @.")
            return
        state["recipient"] = username
        state["step"] = "currency"
        send(
            chat_id,
            "Choose offer currency:",
            [
                [{"text": "Telegram Stars", "callback_data": "currency:stars"}],
                [{"text": "TON", "callback_data": "currency:ton"}],
                [{"text": "Cancel", "callback_data": "cancel"}],
            ],
            False,
        )
        return

    if state["step"] == "amount":
        if not re.fullmatch(r"(?:0|[1-9]\d{0,8})(?:\.\d{1,4})?", text):
            send(chat_id, "Enter a positive number, for example: 150 or 2.5")
            return
        if float(text) <= 0:
            send(chat_id, "The amount must be greater than zero.")
            return

        global next_offer_id
        offer_id = next_offer_id
        next_offer_id += 1
        offer = {
            "id": offer_id,
            "owner": chat_id,
            "gift": state["gift"],
            "recipient": state["recipient"],
            "currency": state["currency"],
            "amount": text,
            "status": "pending",
            "created": int(time.time()),
        }
        offers[offer_id] = offer
        users.pop(chat_id, None)

        sent = send(
            chat_id,
            offer_card(offer),
            [[
                {"text": "Accept", "callback_data": f"accept:{offer_id}"},
                {"text": "Decline", "callback_data": f"decline:{offer_id}"},
            ]],
            False,
        )
        offer["message_id"] = sent["message_id"]
        return


def handle_callback(callback):
    data = callback.get("data", "")
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")
    callback_id = callback["id"]

    if data == "create":
        answer_callback(callback_id)
        start_offer(chat_id)
        return

    if data == "cancel":
        users.pop(chat_id, None)
        answer_callback(callback_id, "Cancelled")
        edit(chat_id, message_id, "Offer creation cancelled.", [])
        return

    if data.startswith("currency:"):
        state = users.get(chat_id)
        if not state or state.get("step") != "currency":
            answer_callback(callback_id, "Start a new offer first.")
            return
        state["currency"] = data.split(":", 1)[1]
        state["step"] = "amount"
        answer_callback(callback_id)
        label = "Stars" if state["currency"] == "stars" else "TON"
        send(chat_id, f"Enter the offer amount in {label}:", preview=False)
        return

    if data.startswith(("accept:", "decline:")):
        action, raw_id = data.split(":", 1)
        offer = offers.get(int(raw_id))
        if not offer or offer["owner"] != chat_id:
            answer_callback(callback_id, "This offer isn't available.")
            return
        if offer["status"] != "pending":
            answer_callback(callback_id, "This offer was already processed.")
            return

        offer["status"] = "accepted" if action == "accept" else "declined"
        status = "Accepted" if action == "accept" else "Declined"
        answer_callback(callback_id, "Status updated")
        edit(
            chat_id,
            message_id,
            offer_card(offer).replace("Status: Pending", f"Status: {status}"),
            [],
        )
        return

    answer_callback(callback_id)


def main():
    if not TOKEN:
        raise RuntimeError("Set BOT_TOKEN in your hosting service's Environment variables.")

    # This demo uses long polling. Remove any webhook before starting polling.
    api("deleteWebhook", {"drop_pending_updates": True})
    offset = None
    print("JojoMarket visual demo is running.")

    while True:
        try:
            params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            updates = api("getUpdates", params)
            for update in updates:
                offset = update["update_id"] + 1
                if "message" in update and update["message"].get("text"):
                    handle_text(update["message"])
                elif "callback_query" in update:
                    handle_callback(update["callback_query"])
        except Exception as exc:
            print(f"Polling error: {type(exc).__name__}: {exc}")
            time.sleep(3)


if __name__ == "__main__":
    main() 
