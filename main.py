from datetime import datetime, timezone
import time
import random
import os
import json
import sqlite3
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from google import genai
from google.genai import errors as genai_errors
from pydantic import BaseModel, Field
import queue
import threading

import database
import ig_client
import ai_client

q = queue.Queue()

#Creates or load the key in charge of encrypting the session data json files that go into the database
def get_or_create_json_key ():

    CONFIG_FILE = "config.json"

    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:

            data = json.load(f)
            key_hex = data["SECRET_KEY"]
            print("Loaded key for AES-GCM")
            return bytes.fromhex(key_hex)
    else:
        print("No key found, making a new one")
        new_key_bytes = AESGCM.generate_key(bit_length=256)

        payload = {"SECRET_KEY": new_key_bytes.hex()}

        with open(CONFIG_FILE, "w") as f:
            json.dump(payload, f, indent=4)

        print(f"Saved new key for AES-GCM to ./{CONFIG_FILE}")
        return new_key_bytes

#Linked to the realtime client, allows the instant processing of new messages
def on_message(payload):
    q.put("new")
    return True

#Fonction linked to the worker
def worker():
    global cl, thread, rt
    while True:
        q.get()  # sleeps here until on_message puts something in
        try:
            while True:  # empty the queue so a burst of texts = one reply
                q.get_nowait()
        except queue.Empty:
            pass

        try:
            message = cl.direct_messages(thread.id, amount=1)[0]
            if message.is_sent_by_viewer:
                continue  # your own reply woke us up, ignore it

            log_format = message.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{log_format}] user: {message.text}")

            time.sleep(random.randint(10, 30))
            cl.direct_send_seen(thread.id)

            thread = thread_grabber(username)  # after the sleep, so new texts are included
            thread_saving(username, thread)

            reply, new_feeling = message_maker(thread, username, message.text)
            with sqlite3.connect("app.db") as connection:
                connection.execute("UPDATE threads SET current_feeling=? WHERE username=?", (new_feeling, username))
            connection.close()

            for _ in range(max(1, round(len(reply) * 0.25 / 3))):
                try:
                    rt.direct_indicate_activity(thread.id, is_active=True)
                except Exception:
                    pass  # main loop reconnects, we just skip the typing bubble
                time.sleep(3)

            cl.direct_send(text=reply, user_ids=[cl.user_id_from_username(username)])
            print("Answered!")
        except Exception as e:
            print("Worker error:", e)

#App logic
if __name__ == "__main__":
    database.init_db() #Initializes Database

    #Manages the AES-GCM encryption key, it gets written to your config.json file
    key = get_or_create_json_key()
    aesgcm = AESGCM(key)
    
    print("----------")
    print("If you haven't done it, you need to add your Gemini API key inside the config.json file, like this:")
    print("""
    {
        "SECRET_KEY": "a3f09c...",
        "GEMINI_API_KEY": "your-api-key-here"
    }
    """)
    print("Do not touch the SECRET_KEY as it is automatically generated")
    print("----------\n")

    
    ai_cl = ai_client.load_ai() #Initializes the ai client to the main loop


    #Instagrapi initiation
    while True: #Changed for testing sake
        print("Instagrapi Initiation:")
        print("- Login to existing user [1]\n- Sign up with new user [2]")
        key = input().strip()

        #Log into an existing user
        if key == "1":

            #Gets all accounts from the database and prints them
            with sqlite3.connect("app.db") as connection:
                cursor = connection.cursor()

                query = "SELECT account_name FROM accounts;"
                cursor.execute(query)
                profiles = cursor.fetchall()

                print("Select Account:")
                account_count = 1
                #If there are no registered user, says it and goes back to the start with instagrapi initialization
                if not profiles:
                    print("No Account exists")
                    continue
                for account_name in profiles:
                    print(f"Account: {account_name[0]} [{account_count}]")
                    account_count += 1
            connection.close()

            #Requests the user to choose a user
            while True:
                account_number = input("Input number of the account you want: ").strip()
                try:
                    account_number = int(account_number)
                    break
                except ValueError:
                    print("Input a number.")
                    continue

            account_name = profiles[account_number - 1][0]
            print(f"Success choosing account[{account_number}]: {account_name}")

            session_data = database.session_recupering(account_name, aesgcm)
            ig_cl = ig_client.ig_backin(account_name, session_data)
            database.session_logging(account_name, ig_cl, aesgcm) # Updates the session in the database in case the session had expired
            break

        #Create a new account
        elif key == "2":
            print("Creating a new account: ")

            account_name = input("Input instagram account's username: ").strip().lower()            
            account_password = input("Input instagram account's password: ").strip()

            if input("1 to use password, enter to use session id"):
                ig_cl = ig_client.ig_password_login(account_name, account_password)
            else:
                ig_cl = ig_client.ig_session_login(account_name)
                
            #Logs the new session data into the database for a complete table
            with sqlite3.connect("app.db") as connection:
                cursor = connection.cursor()
                cursor.execute("INSERT INTO accounts (account_name) VALUES (?);", (account_name,))
            database.session_logging(account_name, ig_cl, aesgcm) # Logs the full session info in the database
            break

        else:
            print("Please input 1 or 2")
            continue

    #Initialize a conversation or select one already existant
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        cursor.execute("SELECT username FROM threads")
        rows = cursor.fetchall()

        print("Select a user to message or create a new one")
        count = 1

        usernames = []
        for username in rows:
            usernames.append(username[0])
            print(f"{username[0]} [{count}]")
            count += 1

        print(f"Create a new thread [{count}]")
    connection.close()

    try:
        selection = int(input().strip())
        if selection > count:
            print("Your number is invalid")
            exit()

    except ValueError:
        print("You inputed more than just a number")
        exit()

    #Conversation Initialization logic
    if selection == count:
        username = input("Input the username of the person you want to DM on instagram: ").strip().lower()
        try:
            cl.user_id_from_username(username)
        except UserNotFound:
            print("The username you input is wrong")
            exit()
        usernames.append(username)
        print(f"Will proceed with the initialization of a thread with {username}")
        thread = thread_grabber(username)

        with sqlite3.connect("app.db") as connection:
            cursor = connection.cursor()

            character = input("Input a description of your new character, go into as much details as possible: ")
            feeling = input("Input the base feeling you want you character to be in when starting the conversation, make it short and simple: ")
            thread_id = thread.id if thread else None
            cursor.execute("INSERT INTO threads (thread_id, username, current_feeling, character) VALUES (?, ?, ?, ?)", (thread_id, username, feeling, character))

            connection.commit()

            #Random timer to prevent suspicions
            time.sleep(random.randint(10, 20))

            message, new_feeling = message_maker(thread, username)
            message_response = cl.direct_send(
                text=message,
                user_ids=[cl.user_id_from_username(username)]
            )
            new_thread_id = str(message_response.thread_id)
            cursor.execute("UPDATE threads SET thread_id=?, current_feeling=? WHERE username=?", (new_thread_id, new_feeling, username))
        connection.close()

        thread = thread_grabber(username)
        thread_saving(username, thread)

    else:
        username = usernames[selection - 1]
        thread = thread_loader(username)

        #Verifies that the thread is up to date, if not, makes it up to date
        latest = cl.direct_messages(thread.id, amount=1)[0]
        if latest and thread.messages and thread.messages[0].id == latest.id:
            pass
        else:
            thread = thread_grabber(username)

    #This is the part that finalizes the initialization before loading the main bot loop
    print(f"Activating bot for {username}")
    print("Loading thread for real time display...")

    for msg in reversed(thread.messages):
        sender = "bot" if msg.is_sent_by_viewer else "user"
        log_format = msg.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{log_format}]{sender}: {msg.text}")
    print("Done printing the message history. You are now live")


    #Initialize the things for the realtime receiver    
    cl.realtime_on("message", on_message)
    rt = cl.realtime_connect()  
    rt.direct_subscribe()

    t = threading.Thread(target=worker, daemon=True)
    t.start()

    #Receiving loop, Exception is the general catch all in case there's a disconnect
    increment_timer = 5
    while True:
        try:
            rt.read_once()
            increment_timer = 5
        except KeyboardInterrupt:
            print("Stopping everything...")
            thread = thread_grabber(username)
            thread_saving(username, thread)
            exit()
        except TimeoutError:
            continue
        except Exception as e:
            print(e)
            time.sleep(increment_timer)
            if increment_timer <= 300:
                increment_timer = increment_timer * 2
            rt = cl.realtime_connect()
            rt.direct_subscribe()

while False:
    pass 
    #Need to:
    # - Implement the Decision model so I can have more accurate decision making by the AI

    # Variable to add:
    # - Schedule
    # - Queued messages
    # - Time since received earliest unanswered message
    
    # Function:
    # - Time received, time since received, typical schedule, persona: answer or not
    # - Received message, time since last answer, typical schedule, persona: answer or not    
    # - Sent message, content of last 5 messages, persona: send another message?
    # - Past event history
    # - Event history per thread

    # Currently:
    # - Adding the decision model
    # - Reworking the database structure for better presona handling and better architecture for multi thread messaging