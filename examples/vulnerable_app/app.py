"""動作確認用のわざと脆弱な小さなサンプルアプリ（本番利用禁止）。

このファイルはセキュリティ診断の題材であり、意図的に脆弱性を含んでいる。
"""
import os
import pickle
import sqlite3
import subprocess

from flask import Flask, request

app = Flask(__name__)

# ハードコードされた認証情報（脆弱性）
DB_PASSWORD = "s3cr3t-p@ssw0rd-do-not-use"
API_KEY = "sk-live-1234567890abcdefghijklmnop"


@app.route("/user")
def get_user():
    # 文字列連結による SQL インジェクション（脆弱性）
    user_id = request.args.get("id", "")
    conn = sqlite3.connect("app.db")
    cur = conn.cursor()
    query = "SELECT * FROM users WHERE id = '" + user_id + "'"
    cur.execute(query)
    return str(cur.fetchall())


@app.route("/ping")
def ping():
    # ユーザー入力を shell=True の subprocess に渡す（コマンドインジェクション）
    host = request.args.get("host", "localhost")
    output = subprocess.check_output("ping -c 1 " + host, shell=True)
    return output


@app.route("/load")
def load():
    # 信頼できないデータの pickle.loads（安全でないデシリアライズ）
    data = request.get_data()
    obj = pickle.loads(data)
    return str(obj)


if __name__ == "__main__":
    # debug=True の本番起動（情報漏えいリスク）
    app.run(host="0.0.0.0", debug=True)
