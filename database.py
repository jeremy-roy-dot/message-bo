import sqlite3
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

#Initialize the database for the first time, if you later modify the tables, it will check and add them
def init_db() -> bool:
    with sqlite3.connect("app.db") as connection: 
        cursor = connection.cursor()

        create_table_query = """
        -- Session_nounce and _data are the session information, it can load on successful reinitialization
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            username VARCHAR(30) NOT NULL UNIQUE,
            session_nonce BLOB,
            session_data BLOB
        );

        -- Username is the username of the receiver (not the bot), persona is the persona name, unanswered_messages is a list put into json that stores the messages in the thread that haven't been answered.
        CREATE TABLE IF NOT EXISTS threads (
            thread_id TEXT PRIMARY KEY,
            username VARCHAR(30) NOT NULL UNIQUE,
            persona VARCHAR(30) NOT NULL,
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
            persona VARCHAR(30) NOT NULL
        );
        
        -- Table that holds events that can happen randomly, length in minutes
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY,
            name VARCHAR(30) NOT NULL,
            description TEXT NOT NULL,
            length INTEGER NOT NULL
        );

        -- table that holds events that happened to personas linked with the thread_id
        CREATE TABLE IF NOT EXISTS event_history (
            id INTEGER PRIMARY KEY,
            persona VARCHAR(30) NOT NULL,
            thread_id TEXT NOT NULL,
            event_id INTEGER NOT NULL,
            date TEXT NOT NULL
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username on users(username);

        CREATE INDEX IF NOT EXISTS idx_schedules_persona on schedule(persona);

        CREATE INDEX IF NOT EXISTS idx_history_persona on event_history(persona);
        """

        cursor.executescript(create_table_query)
        print("Succesfully initialized database!")
    return True

#Saves the sessions.json file from the instagrapi client to the database of the user
def session_logging (username) -> bool:
    client = ensure_logged_in("session_logging")
    session_bytes = json.dumps(client.get_settings()).encode()
    nonce = os.urandom(12)
    ciphertext = AESGCM.encrypt(nonce, session_bytes, username.encode())

    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        update_query = """
        UPDATE users
        SET session_nonce = ?, session_data = ?
        WHERE username = ?;
        """
        cursor.execute(update_query, [nonce, ciphertext, username])

        print("Session succesfully saved to database")
    return True

#Loads the session data from the database into the instagrapi client
def session_recupering (username):

    with sqlite3.connect("app.db") as connection:
        cursor = connection.cursor()

        retrieve_query = """
        SELECT session_nonce, session_data FROM users WHERE username = ?
        """

        cursor.execute(retrieve_query, [username])
        row = cursor.fetchone()

        session_dict = json.loads(str(AESGCM.decrypt(row[0], row[1], username.encode()).decode()))
    return session_dict
