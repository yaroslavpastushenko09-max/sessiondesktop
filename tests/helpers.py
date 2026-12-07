import sqlite3, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.models import Msg


def make_msg(i, chat=1, text="", date=1_700_000_000, **kw):
    base = dict(chat_id=chat, msg_id=i, date=date + i, sender_id=10, sender_name="Іван Петров",
                sender_username="ivanpetrov", text=text or f"повідомлення {i}")
    base.update(kw)
    return Msg(**base)


def make_telethon_session(path, auth=True, pyrogram=False):
    con = sqlite3.connect(path)
    if pyrogram:
        con.execute("CREATE TABLE sessions(dc_id INTEGER, api_id INTEGER, test_mode INTEGER, auth_key BLOB, date INTEGER, user_id INTEGER, is_bot INTEGER)")
        con.execute("INSERT INTO sessions VALUES(2,1,0,x'00',0,1,0)")
    else:
        con.execute("CREATE TABLE version(version integer primary key)")
        con.execute("CREATE TABLE sessions(dc_id integer primary key, server_address text, port integer, auth_key blob, takeout_id integer)")
        con.execute("INSERT INTO sessions VALUES(2,'149.154.167.51',443,?,NULL)", (b"k" * 256 if auth else None,))
    con.commit(); con.close()
