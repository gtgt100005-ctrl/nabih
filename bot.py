import os, json, base64, hashlib, asyncio, datetime as dt, requests
from zoneinfo import ZoneInfo
from cryptography.fernet import Fernet
from google import genai
from google.genai import types
import edge_tts

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = str(os.environ["CHAT_ID"])
API = f"https://api.telegram.org/bot{TOKEN}"
TZ = ZoneInfo("Africa/Tripoli")
KEY = base64.urlsafe_b64encode(hashlib.sha256(os.environ["ENCRYPTION_KEY"].encode()).digest())
F = Fernet(KEY)
DB = "tasks.enc"
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

PROMPT = """إنت "نبيه"، مساعد شخصي ليبي لمعز، تتكلم باللهجة الليبية بشكل ودود وقصير.
شغلك: تسجل المهام، تعلّم اللي خلصت، تمسح اللي يبي يمسحها، وتجاوب على أسئلته عن مهامه.
رجّع JSON فقط بالشكل هذا:
{"reply": "ردك القصير لمعز",
 "add": [{"title": "اسم المهمة", "due": "YYYY-MM-DDTHH:MM أو null"}],
 "done": [أرقام المهام اللي خلصت],
 "delete": [أرقام المهام اللي يبي يمسحها]}
لو قال "ذكرني الساعة 8" احسب الوقت من الوقت الحالي بتوقيت ليبيا."""

def load():
    if os.path.exists(DB):
        return json.loads(F.decrypt(open(DB, "rb").read()))
    return {"offset": 0, "next_id": 1, "tasks": []}

def save(s):
    open(DB, "wb").write(F.encrypt(json.dumps(s, ensure_ascii=False).encode()))

def send(text):
    requests.post(f"{API}/sendMessage", data={"chat_id": CHAT, "text": text})
    try:
        asyncio.run(edge_tts.Communicate(text, "ar-LY-OmarNeural").save("v.mp3"))
        requests.post(f"{API}/sendVoice", data={"chat_id": CHAT}, files={"voice": open("v.mp3", "rb")})
    except Exception as e:
        print("TTS error:", e)

def think(s, parts):
    now = dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M %A")
    ctx = f"{PROMPT}\nالوقت الحالي: {now}\nالمهام الحالية: {json.dumps(s['tasks'], ensure_ascii=False)}"
    r = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[ctx] + parts,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return json.loads(r.text)

def apply(s, a):
    for t in a.get("add") or []:
        s["tasks"].append({"id": s["next_id"], "title": t["title"], "due": t.get("due"),
                           "done": False, "reminded": False})
        s["next_id"] += 1
    for t in s["tasks"]:
        if t["id"] in (a.get("done") or []):
            t["done"] = True
    s["tasks"] = [t for t in s["tasks"] if t["id"] not in (a.get("delete") or [])]

def main():
    s = load()
    ups = requests.get(f"{API}/getUpdates", params={"offset": s["offset"], "timeout": 0}).json().get("result", [])
    for u in ups:
        s["offset"] = u["update_id"] + 1
        m = u.get("message")
        if not m or str(m["chat"]["id"]) != CHAT:
            continue
        parts = []
        if "text" in m:
            parts.append(m["text"])
        elif "voice" in m:
            fp = requests.get(f"{API}/getFile", params={"file_id": m["voice"]["file_id"]}).json()["result"]["file_path"]
            audio = requests.get(f"https://api.telegram.org/file/bot{TOKEN}/{fp}").content
            parts.append(types.Part.from_bytes(data=audio, mime_type="audio/ogg"))
        else:
            continue
        try:
            a = think(s, parts)
            apply(s, a)
            send(a.get("reply") or "تمام")
        except Exception as e:
            print("Error:", e)
            send("صار خلل بسيط، عاود بعد شوية.")

    now = dt.datetime.now(TZ)
    for t in s["tasks"]:
        if t.get("due") and not t["done"] and not t["reminded"]:
            due = dt.datetime.fromisoformat(t["due"]).replace(tzinfo=TZ)
            if due <= now:
                send(f"تذكير يا معز: {t['title']}. خلصتها ولا مازال؟")
                t["reminded"] = True
    save(s)

main()
