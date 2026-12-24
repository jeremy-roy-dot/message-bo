import sqlite3
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

#Initialize the database for the first time, if you later modify the tables, it will check and add them
def init_db() -> bool:
    with sqlite3.connect("app.db") as connection: 
        cursor = connection.cursor()

        create_table_query = """
        -- Session_nounce and session_data are the session information, it can load on successful reinitialization
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY,
            account_name VARCHAR(30) NOT NULL UNIQUE,
            session_nonce BLOB,
            session_data BLOB
        );

        -- Username is the username of the receiver (not the bot), persona is the persona name, unanswered_messages is a list put into json that stores the messages in the thread that haven't been answered.
        CREATE TABLE IF NOT EXISTS threads (
            thread_id TEXT PRIMARY KEY,
            username VARCHAR(30) NOT NULL UNIQUE,
            persona VARCHAR(30),
            thread_data BLOB,
            thread_nonce BLOB,
            unanswered_messages TEXT
        );

        -- Table with all the persona you made
        CREATE TABLE IF NOT EXISTS persona (
            name VARCHAR(30) PRIMARY KEY,
            personality TEXT NOT NULL,
            current_feeling TEXT
        );
        
        -- Table with the events that are part of a persona's schedule, length is in minutes, persona is the presona that has it
        CREATE TABLE IF NOT EXISTS schedule (
            id INTEGER PRIMARY KEY,
            name VARCHAR(30) NOT NULL,
            description TEXT NOT NULL,
            length INTEGER NOT NULL,
            persona VARCHAR(30) NOT NULL,
            weekday VARCHAR(30) NOT NULL,
            start_time VARCHAR(30) NOT NULL,
            availability INTEGER NOT NULL,
            allows_phone BOOLEAN NOT NULL
        );

        -- table that holds events that happened to personas linked with the thread_id
        CREATE TABLE IF NOT EXISTS event_history (
            id INTEGER PRIMARY KEY,
            persona VARCHAR(30) NOT NULL,
            thread_id TEXT NOT NULL,
            event_name VARCHAR(30) NOT NULL,
            event_description TEXT NOT NULL,
            event_length INTEGER NOT NULL,
            event_availability INTEGER NOT NULL,
            date TEXT NOT NULL
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_account_name on accounts(account_name);

        CREATE INDEX IF NOT EXISTS idx_schedules_persona on schedule(persona);

        CREATE INDEX IF NOT EXISTS idx_history_persona on event_history(persona);
        """

        cursor.executescript(create_table_query)
        print("Succesfully initialized database!")
    return True

#Saves the sessions.json file from the instagrapi client to the database of the user
def session_logging (account_name, client, aesgcm) -> bool:
    session_bytes = json.dumps(client.get_settings()).encode()
    nonce = os.urandom(12)
    ciphertext = aesgcm.encrypt(nonce, session_bytes, account_name.encode())

    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        update_query = """
        UPDATE accounts
        SET session_nonce = ?, session_data = ?
        WHERE account_name = ?;
        """
        cursor.execute(update_query, (nonce, ciphertext, account_name))

        print("Session succesfully saved to database")
    return True

#Loads the session data from the database into the instagrapi client
def session_recupering (account_name, aesgcm):

    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        retrieve_query = """
        SELECT session_nonce, session_data FROM accounts WHERE account_name = ?
        """
        cursor.execute(retrieve_query, (account_name,))
        row = cursor.fetchone()

        session_dict = json.loads(str(aesgcm.decrypt(row[0], row[1], account_name.encode()).decode()))
    return session_dict

#Saves a new persona to the database
def persona_init (name, personality, current_feeling):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()
        cursor.execute("INSERT INTO persona VALUES (?, ?, ?)", (name, personality, current_feeling))
    connection.close()
    print(f"Created the persona {name}")

#Grabs the content of a persona
def persona_fetching (username):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()
        persona_name = cursor.execute("SELECT persona FROM threads WHERE username=?", (username,)).fetchone()[0]
        persona_personality = cursor.execute("SELECT personality FROM persona WHERE name=?", (persona_name,)).fetchone()[0]
    connection.close()
    return persona_name, persona_personality

def persona_delete (name):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        cursor.execute("DELETE FROM persona WHERE name=?", (name,))
        cursor.execute("DELETE FROM event_history WHERE persona=?", (name,))
        cursor.execute("DELETE FROM schedule WHERE persona=?", (name,))
        cursor.execute("UPDATE threads SET persona = NULL WHERE persona=?", (name,))

    connection.close()
    print(f"Deleted the persona {name}")


def user_delete (username):
    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        cursor.execute("DELETE FROM threads WHERE username=?", (username,))
        print(f"Deleted user: {username} from the database")
    connection.close()