from ig_client import Client
from instagrapi.exceptions import BadPassword, UnknownError, LoginRequired, ChallengeRequired, ClientBadRequestError, TwoFactorRequired, ChallengeError, ChallengeUnknownStep, ChallengeSelfieCaptcha, RecaptchaChallengeForm, ClientError, UserNotFound
from instagrapi.mixins.challenge import ChallengeChoice
from instagrapi.types import DirectThread
import sqlite3
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

#Security function used to raise an error if the client is not initialized and if it is then it sets client to cl
def ensure_logged_in(action_name: str) -> Client:
    global cl
    if cl is None:
        raise LoginRequired(f"{action_name} cannot run before the Instagram client is initialized.")
    if getattr(cl, "user_id", None) is None:
        raise LoginRequired(f"{action_name} cannot run before logging in.")
    return cl

#Saves the thread object
def thread_saving (username, thread):

    thread_bytes = thread.model_dump_json().encode()

    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, thread_bytes, username.encode())

    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()
        update_query = """
        UPDATE threads SET thread_id=?, thread_nonce=?, thread_data=?
        WHERE username=?;
        """
        cursor.execute(update_query, [str(thread.id), nonce, ciphertext, username])
    connection.close()

    print(f"Thread with {thread.users[0].username} has been properly saved and encrypted to the database")
    return True

#Loads the thread obejct from the database
def thread_loader (username):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        cursor.execute("SELECT thread_nonce, thread_data FROM threads WHERE username=?", (username,))
        row = cursor.fetchone()

        if not row:
            return False

        nonce, ciphertext = row

        decrypted_thread_bytes = aesgcm.decrypt(nonce, ciphertext, username.encode())
        json_string = decrypted_thread_bytes.decode()

        thread_object = DirectThread.model_validate_json(json_string)
    connection.close()

    return thread_object

#Deleted a thread from the list
def thread_remover ():
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        #Displays the existing users
        cursor.execute("SELECT username, thread_id FROM threads")
        row = cursor.fetchall()
        if not row:
            print("No thread exists")
            return False
        print("Choose a thread to delete")
        count = 1
        for username, thread_id in row:
            print(f"{username} [{count}]")
            count += 1
        try:
            choice = int(input("Select: ").strip())
        except ValueError:
            print("You didn't input a number")
            exit()
        if choice > len(row):
            print("Choice not in the list")
            exit()

        thread_id = row[choice - 1][1]
        cursor.execute("DELETE FROM threads WHERE thread_id=?", (thread_id, ))
        print(f"Successfully removed the thread with {row[choice - 1][0]} from the db")
        return True

#Log the user in, will need to be used in the instagrapi full client loading logic later
def instagrapi_password_login (username, password) -> bool:
    global cl
    if cl is None:
        raise LoginRequired("Instagram client was not initialized before login.")

    cl.challenge_code_handler = challenge_code_handler

    try: #to login
        cl.login(username, password)
        print("You're logged in!")
        return True
    except TwoFactorRequired:
        print("2FA triggered")
        twoFA_code = input("Input you code from your authentificator app: ").strip()
        if cl.login(username, password, verification_code=twoFA_code):
            print("You are logged in!")
            return True
        else:
            print("There's been an issue, please restart")
            return False

#Loads back the session if it exists
def instagrapi_backin (username) -> bool:
    global cl
    if cl is None:
        raise LoginRequired("Instagram client was not initialized before restoring a session.")

    session_data = session_recupering(username)
    cl.set_settings(session_data)

    try:
        if getattr(cl, "user_id", None) is None:
            raise LoginRequired("Session restore attempted before login.")
        cl.get_timeline_feed()
        print("You are logged in")
        return True
    
    except LoginRequired: #session is expired
        old_settings = cl.get_settings()
        cl.set_settings({})
        cl.set_uuids(old_settings["uuids"])
        cl.set_device(old_settings["device_settings"])
        cl.set_user_agent(old_settings["user_agent"])
        if input("You need to login again as your session has expired. [1] to use password [2] to use a new session id: ") == "1":
            password = input("You must input your password")
            if not instagrapi_password_login(username, password):
                print("Stopping program")
                exit()
            if not (database.session_logging(username) == True):
                print("There's been an issue, stopping program")
                exit()
            print("You are logged in")
            return True
        else:
            print("Using a session id")
            print(f"Please acquire a session id from a web browser for {username} and input it")
            session_id = input("Input session id: ").strip()
            cl.login_by_sessionid(session_id)
            session_logging(username)
            print("You are logged in") #This might be false
            return True

#Handles the code request from instagram
def challenge_code_handler (username, choice):
    print(f"Challenge triggered for {username}")
    if choice == ChallengeChoice.SMS:
        return input("Input your code received via SMS: ").strip()
    if choice == ChallengeChoice.EMAIL:
        return input("Input your code received via Email: ").strip()
    return False

#Grabs the thread object from instagram, this contains everything about the specific thread
def thread_grabber(username):
    cl = ensure_logged_in("thread_grabber")

    user_id = cl.user_id_from_username(username)
    result = cl.direct_thread_by_participants([int(user_id)])
    thread_id = result.get("thread", {}).get("thread_id")

    return cl.direct_thread(thread_id=thread_id, amount=1000)