from dotenv import load_dotenv
import os
import openai
import re
from slack_bolt.adapter.flask import SlackRequestHandler
from flask import Flask, request
from slack_bolt import App
import time
import threading
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from collections.abc import MutableSet

# Track last processed timestamps per DM channel
last_seen_ts = {}

load_dotenv()  # Load environment variables from .env

# Set your tokens and Assistant ID
SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"] 
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]  
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_ASSISTANT_ID = os.environ["OPENAI_ASSISTANT_ID"]
SLACK_SIGNING_SECRET = os.environ["SLACK_SIGNING_SECRET"]
HENRY_USER_TOKEN = os.environ["HENRY_USER_TOKEN"]
REVE_SLACK_USER_TOKEN = os.environ["REVE_SLACK_USER_TOKEN"]
HENRY_USER_ID = os.environ["HENRY_USER_ID"]
REVE_USER_ID = os.environ["REVE_USER_ID"]
SARAH_USER_ID = os.environ["SARAH_USER_ID"]

EXCLUDED_USER_IDS = os.environ["EXCLUDED_USER_IDS"]



# MODE TOGGLE: Set to True for socket mode, False for Flask mode (Render)
USE_SOCKET_MODE = False

# Configure OpenAI
openai.api_key = OPENAI_API_KEY

last_timestamp = None


# Initialize Slack app
app = App(token=SLACK_BOT_TOKEN, signing_secret=SLACK_SIGNING_SECRET)
handler = SlackRequestHandler(app)
flask_app = Flask(__name__)

CHATBOT_TESTING_CHANNEL_ID = ""#"C08U10PEB63"

# list of trivial messages to ignore (case-insensitive, stripped)
TRIVIAL_MESSAGES = {
    "thanks", "thank you", "thx", "👍", "ok", "cool", "got it", "kk", "👌", "understood", "yep", "yes", "no", "sure"
}

def is_trivial_message(text: str) -> bool:
    text = text.strip().lower()
    return len(text) <= 12 and text in TRIVIAL_MESSAGES

# Send sanitized message to OpenAI Assistant and get reply
def get_assistant_reply(user_message, logger):
    thread = openai.beta.threads.create()

    openai.beta.threads.messages.create(
        thread_id=thread.id,
        role="user",
        content=user_message,
    )

    run = openai.beta.threads.runs.create(
        thread_id=thread.id,
        assistant_id=OPENAI_ASSISTANT_ID
    )

    timeout = 60 
    start = time.time()
    while time.time() - start < timeout:
        run_status = openai.beta.threads.runs.retrieve(
            thread_id=thread.id,
            run_id=run.id
        )
        if run_status.status == "completed":
            break
        time.sleep(1)
    else:
        logger.warning("Assistant run timed out.")
        reply = "Sorry, I timed out while processing your request."
        return reply

    messages = openai.beta.threads.messages.list(thread_id=thread.id)

    return next(
        (m.content[0].text.value for m in messages.data if m.role == "assistant"),
        "I'm not sure how to respond."
    )

def clean_assistant_reply(text):
    # Remove OpenAI-style source citations like  
    return re.sub(r"【\d+:\d+†.*?】|\[.*?\]|\(.*?Knowledge Base.*?\)", "", text).strip()


def poll_reve_incoming_dms():
    print("[Reve] Polling thread started...")
    client = WebClient(token=os.environ["REVE_SLACK_USER_TOKEN"])

    # Initial discovery of DM channels
    try:
        ims = client.conversations_list(types="im")["channels"]
    except SlackApiError as e:
        print(f"[Reve] Failed to list IMs: {e.response['error']}")
        return

    # Initialize last_seen_ts with latest message timestamp
    # This ensures we only respond to new messages that arrive after the bot starts, and not to the entire DM history
    for im in ims:
        channel_id = im["id"]
        try:
            history = client.conversations_history(channel=channel_id, limit=1)
            messages = history.get("messages", [])
            if messages:
                last_seen_ts[channel_id] = float(messages[0]["ts"])
            else:
                last_seen_ts[channel_id] = time.time()
        except SlackApiError as e:
            print(f"[Reve] Failed to get initial message for {channel_id}: {e.response['error']}")
            last_seen_ts[channel_id] = time.time()

    while True:
        for im in ims:
            channel_id = im["id"]
            user_id = im.get("user")

            if user_id in EXCLUDED_USER_IDS:
                continue

            try:
                history = client.conversations_history(channel=channel_id, limit=1)
                messages = history.get("messages", [])
                if not messages:
                    continue

                msg = messages[0]
                ts = float(msg["ts"])
                sender = msg.get("user")

                if sender not in EXCLUDED_USER_IDS and ts > last_seen_ts.get(channel_id, 0):
                    text = msg.get("text", "").strip()
                    if not text:
                        continue

                    if is_trivial_message(text):
                        print(f"[Reve] Skipping trivial message: {text}")
                        last_seen_ts[channel_id] = ts
                        continue

                    print(f"[Reve] New DM from {sender}: {text}")
                    
                    #build prompt for the assistant to respond on behalf of Reve, and to use the knowledge base when applicable
                    prompt = (
                        "The following is a message sent to Reve. "
                        "In your response, mention that you are RevAI responding on behalf of Reve. "
                        "Be helpful, and always use the knowledge base when applicable.\n\n"
                        f"{text}"
                    )

                    raw_reply = get_assistant_reply(prompt, flask_app.logger)
                    cleaned_reply = clean_assistant_reply(raw_reply)

                    client.chat_postMessage(channel=channel_id, text=cleaned_reply)
                    last_seen_ts[channel_id] = ts
                    
                #wait between checking each channel to not overload API
                time.sleep(2)

            except SlackApiError as e:
                if e.response.status_code == 429:
                    retry_after = int(e.response.headers.get("Retry-After", 30))
                    print(f"[Reve] Rate limited. Sleeping for {retry_after} seconds.")
                    time.sleep(retry_after)
                else:
                    print(f"[Reve] Slack API error: {e.response['error']}")
                    time.sleep(5)
            except Exception as e:
                print(f"[Reve] Unexpected error: {e}")
                time.sleep(15)

        time.sleep(5)


#General USER DM Loop,not called currently
def poll_user_dms_for(user_token, user_id, name):
    client = WebClient(token=user_token)
    last_ts = None
    dm_channel_id = None

    print(f"[{name}] Polling started.")

    while True:
        try:
            ims = client.conversations_list(types="im")
            for im in ims["channels"]:
                if im["user"] == user_id:
                    dm_channel_id = im["id"]
                    break

            if dm_channel_id:
                history = client.conversations_history(
                    channel=dm_channel_id,
                    oldest=last_ts or "0",
                    limit=5
                )
                messages = sorted(history.get("messages", []), key=lambda m: float(m["ts"]))

                for msg in messages:
                    ts = msg["ts"]
                    if float(ts) <= float(last_ts or "0"):
                        continue

                    if msg.get("user") == user_id and not msg.get("bot_id"):
                        text = msg["text"]
                        print(f"[{name}] New DM: {text}")

                        prompt = (
                            f"The following is a message in a DM with {name}. "
                            "In your response, mention that you are RevAI responding on their behalf."
                            " Use knowledge base if applicable. " + text
                        )

                        reply = get_assistant_reply(prompt, flask_app.logger)

                        client.chat_postMessage(channel=dm_channel_id, text=reply)

                        last_ts = ts
 
            time.sleep(5)

        except SlackApiError as e:
            print(f"[{name}] Slack API error: {e.response['error']}")
            time.sleep(10)
        except Exception as e:
            print(f"[{name}] Unexpected error: {e}")
            time.sleep(10)



#Events for the bot to respond to in real time (instead of polling, which is what the above functions do)
@app.event("app_home_opened")
def handle_install(event, context):
    user_id = event["user"]
    user_token = REVE_SLACK_USER_TOKEN 

@app.event("message")
def handle_message(event, say, logger):
    # Skip bot messages and other subtypes
    if "subtype" in event:
        return
    
    if event.get("bot_id"):
        return
    
    channel_type = event.get("channel_type")
    user_message = event["text"]
    channel = event["channel"]

    # Respond in direct messages (channel_type = "im")
    if channel_type == "im":
        logger.info(f"DM message received: {user_message}")

        reply = get_assistant_reply(user_message, logger)
        say(reply)

    # Respond to messages in the chatbot channel
    elif channel == CHATBOT_TESTING_CHANNEL_ID:
        logger.info(f"Message in chatbot testing received: {user_message}")

        reply = get_assistant_reply(user_message, logger)
        say(reply)


@app.event("app_mention")
def handle_mention(event, say, logger):
    user_message = event["text"]
    channel = event["channel"]

    reply = get_assistant_reply(user_message, logger)

    say(reply, channel=channel)

# Slack events endpoint
@flask_app.route("/slack/events", methods=["POST"])
def slack_events():
    return handler.handle(request)

def startup():
    if not USE_SOCKET_MODE:
        print("Starting DM polling thread...")
        try:
             threading.Thread(
                target=poll_reve_incoming_dms,
                daemon=True
            ).start()
            # threading.Thread(
            #     target=poll_user_dms_for,
            #     args=(HENRY_USER_TOKEN, HENRY_USER_ID, "Henry"),
            #     daemon=True
            # ).start()

            # threading.Thread(
            #     target=poll_user_dms_for,
            #     args=(REVE_SLACK_USER_TOKEN, REVE_USER_ID, "Reve"),
            #     daemon=True
            # ).start()
        except Exception as e:
            print(f"Failed to start DM polling thread: {e}")

# Trigger startup logic on import (safe for Render)
startup()

if __name__ == "__main__":
    if USE_SOCKET_MODE:
        from slack_bolt.adapter.socket_mode import SocketModeHandler
        SocketModeHandler(app, SLACK_APP_TOKEN).start()
    else:
        flask_app.run(debug=True, host="0.0.0.0", port=3000)
