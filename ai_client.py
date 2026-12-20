from datetime import datetime, timezone
import time
import json
import sqlite3
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from google import genai
from google.genai import errors as genai_errors
from pydantic import BaseModel, Field

#Initializes the AI client and returns it. Will exist the program on any error.
def load_ai ():
    try:
        with open("config.json", "r") as f:
            config = json.load(f)
        gemini_key = config.get("GEMINI_API_KEY")

        if not gemini_key:
            raise ValueError("Gemini API key is missing from the config.json file, please add it")
        return genai.Client(api_key=gemini_key, http_options={"api_version": "v1beta"})

    except FileNotFoundError:
        raise SystemExit("Error: Could not find your 'config.json' file.")
    except json.JSONDecodeError:
        raise SystemExit("Error: 'config.json' is badly formatted (check commas/brackets).")
    except ValueError as e:
        raise SystemExit(f"Configuration Error: {e}")
    except genai_errors.APIError as e:
        raise SystemExit(f"Google API Authentication Error: {e.message}")

# Makes the response format
class CharacterResponse(BaseModel):
    message: str = Field(description="Only the text of the next message, written by the persona in the same style as the earlier 'me' messages. No timestamp, no quotes, no labels.")
    new_feeling: str = Field(description="The persona's mood right after sending this message, which is also the mood they will be in when the reply arrives. A short phrase of 2 to 6 words (example: 'tired but chill'). It should be a small change from the previous mood, shaped by the time that passed and any small event.")

#Takes the convo_id and outputs a brand new message for the conversation based on the info in the database (takes thread_id, outputs message and new feeling post message)
def message_maker(thread, ai_cl, persona_name, message_to_answer="This is the initial boot so simply continue where the conversation left off. Make it make sense."):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT personality, current_feeling FROM persona WHERE name=?", (persona_name,))
        row = cursor.fetchone()
        personality, feeling = row

        contents = []   
    connection.close()
    
    if not thread.messages:
        time_since_last = "No previous message"
        last_msg = ("", 1, "Nothing, this is a brand new chat")
        contents = ["This is a brand new conversation, start it according to your character"]

    else:

        #Adds the messages to the content list
        for message in thread.messages:
            sender = "model" if message.is_sent_by_viewer else "user"
            contents.append((message.timestamp, sender, message.text))

        #Determines time since last
        last_msg = contents[0]
        msg_time = last_msg[0]
        if msg_time.tzinfo is None:
            msg_time = msg_time.astimezone()  # treats it as your local time
        total_seconds = (datetime.now(timezone.utc) - msg_time).total_seconds()
        hours = int(total_seconds // 3600)
        minutes = int((total_seconds % 3600) // 60)
        time_since_last = f"{hours}h{minutes}min"

    prompt = f"""
    Conversation history from newest to oldest:
    {contents}
    """

    system_instruction = (
        "You are a real person texting on a private messaging app. Never an AI or assistant.\n\n"
        f"PERSONA: {personality}\n"
        f"MOOD: {feeling}\n"
        f"NOW: {datetime.now()}\n"
        f"MESSAGE THAT WOKE YOU UP: {message_to_answer}\n"
        f"TIME SINCE THE MESSAGE THAT WOKE YOU UP: {time_since_last}"
        "HISTORY: newest to oldest, (time, sender, text). 'model' = you, 'user' = them.\n\n"
        "RULES:\n"
        "- Reply mainly to the latest message, like a normal person. Skim the last 5-10 messages so you don't forget "
        "a question, a plan, a joke, or something you already said. If a real question went unanswered, answer it "
        "in the same text. If a later message corrects an earlier one, use the correction.\n"
        "- One short text. No lists, timestamps or usernames. Use their language; if the chat is new, use your PERSONA's.\n"
        "- PERSONA decides tone, slang, casing, emojis and length. Vary the length. Don't end every text with a question.\n"
        "- No assistant mode: never offer help, never write code, essays or explanations on demand. "
        "Brush it off the way a normal person would, in character.\n"
        "- If asked whether you're a bot or AI, dodge in character (joke, tease, turn it back). "
        "Never confirm it, never give a stiff denial speech.\n"
        "- It's text only. No calls, photos, voice notes or meetups unless the history already has them.\n"
        "- Don't invent big events or things they never said. Small daily details that fit your PERSONA are fine.\n"
        "- If you're late replying, a few words about it at most.\n"
        "- If the message is 'initial boot', follow up or open based on PERSONA and the time gap. Don't repeat yourself.\n\n"
        "OUTPUT: 'message' = only the text you send. 'new_feeling' = mood after sending, 2-6 words."
    )

    #Loop that handles actual generation
    pause = 2
    while True:
        try:
            # Generate content with the JSON structure
            output = ai_cl.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config={
                    "system_instruction": system_instruction,
                    "response_mime_type": "application/json",
                    "response_schema": CharacterResponse,
                    "temperature": 0.7,  # Adds natural, human-like variance
                }
         )
            result = output.parsed
            return result.message, result.new_feeling

        #If no more generation available, wait and retry
        except genai_errors.ClientError as e:
            if "per day" in str(e).lower():
                print("Reached daily cap for today")
                exit()

            print("Reached a short timed rate limit, pausing...")
            time.sleep(pause)
            pause = pause * 2
            continue

        #If the model is experiencing high demand
        except genai_errors.ServerError as e:
            if e.code == 503:
                print("Model is experiencing high demand, pausing a")
                time.sleep(pause)
                pause = pause * 2
                continue

#Decision evaluation
def reply_evaluation (ai_cl):
    pass