import os,json,uuid
from pathlib import Path
from datetime import date,timedelta
from io import BytesIO
import streamlit as st
import pandas as pd
import altair as alt
try:
 from google import genai
except ImportError: genai=None
try:
 from gtts import gTTS
except ImportError: gTTS=None

DB=Path(__file__).parent/"lingolift_data.json"
TODAY=date.today().isoformat()
st.set_page_config(page_title="LingoLift | Language Learning Companion",layout="wide")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
.stApp{background:radial-gradient(ellipse at 85% 0%,#8e294044,transparent 34%),linear-gradient(140deg,#160d14,#1d1019 55%,#24111b);color:#fff5f8;font-family:'DM Sans',sans-serif}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#29141e,#190e16);border-right:1px solid #59303e}
.block-container{max-width:1450px;padding-top:1.6rem} h1,h2,h3,h4{font-family:'Manrope',sans-serif!important;color:#fff4f7!important}
p,label{color:#e2c5cf} div[data-testid="stMetric"]{background:linear-gradient(145deg,#351c29,#25141e);border:1px solid #603747;padding:17px;border-radius:18px}
div[data-testid="stMetricLabel"]{color:#d9aebe} div[data-testid="stMetricValue"]{color:#ffe3ec}
.stButton>button,.stDownloadButton>button{border-radius:12px;border:1px solid #e77c9b;background:linear-gradient(110deg,#c43e63,#8f2949);color:#fff5f8;font-weight:700;padding:.62rem 1rem}
.stButton>button:hover,.stDownloadButton>button:hover{border-color:#ffd0df;transform:translateY(-1px);color:white;box-shadow:0 9px 24px #d94f7044}
.stTextInput input,.stTextArea textarea,.stSelectbox div[data-baseweb="select"],.stNumberInput input{background:#1c1119!important;color:#fff2f6!important;border:1px solid #694052!important;border-radius:11px!important}
.stTabs [data-baseweb="tab"]{background:#2a1721;border-radius:10px 10px 0 0;color:#e9bdcb}
.stTabs [aria-selected="true"]{background:#6f2c43!important;color:#ffe1e9!important}
.hero{background:radial-gradient(circle at 82% 45%,#ff9fbe3b,transparent 27%),linear-gradient(115deg,#572238,#321824 68%,#492031);border:1px solid #a64c6b88;border-radius:24px;padding:28px 32px;margin-bottom:22px;box-shadow:0 18px 55px #0005;position:relative}
.kicker{color:#ffc4d6;font-size:.72rem;font-weight:800;letter-spacing:2px}.hero-title{font:800 2.25rem 'Manrope';line-height:1.12;color:#fff5f8;margin:.45rem 0}
.hero-title span{color:#ffc4d6}.hero-copy{color:#f0cbd7;max-width:680px}.hero-icon{position:absolute;right:8%;top:9%;font-size:6rem}
.panel{background:linear-gradient(145deg,#321b27,#24141e);border:1px solid #593444;border-radius:18px;padding:19px 21px;margin-bottom:14px}
.panel-label{font-size:.68rem;color:#ffabc4;font-weight:800;letter-spacing:1.6px}.word-title{font:800 2.1rem 'Manrope';color:#fff5f8;margin:.3rem 0}
.tip{border-left:3px solid #ff9fbe;background:#ffb4cc12;padding:12px 14px;border-radius:0 11px 11px 0;color:#ffe4ed}
.muted{font-size:.82rem;color:#c4a8b2} div[data-testid="stExpander"]{background:#291722;border:1px solid #593444;border-radius:14px}
.stProgress>div>div>div>div{background:linear-gradient(90deg,#b9365b,#ffc4d6)}
footer{color:#a98091;text-align:center;padding:25px 0 0;font-size:.72rem;letter-spacing:1.2px}
</style>
""",unsafe_allow_html=True)

def blank(): return {"words":[],"activity":{},"daily_goal":8,"streak":0,"last_active":None,"reviews":[]}
def load():
 if DB.exists():
  try:
   d=json.loads(DB.read_text(encoding="utf-8")); x=blank(); x.update(d); return x
  except Exception: pass
 return blank()
if "db" not in st.session_state: st.session_state.db=load()
if "generated" not in st.session_state: st.session_state.generated=None
if "queue" not in st.session_state: st.session_state.queue=[]
if "qidx" not in st.session_state: st.session_state.qidx=0
if "revealed" not in st.session_state: st.session_state.revealed=False
if "score" not in st.session_state: st.session_state.score=[0,0]
db=st.session_state.db
def save(): DB.write_text(json.dumps(db,indent=2,ensure_ascii=False),encoding="utf-8")
def touch():
 last=db.get("last_active")
 if last!=TODAY:
  try: db["streak"]=db.get("streak",0)+1 if last and (date.today()-date.fromisoformat(last)).days==1 else 1
  except Exception: db["streak"]=1
  db["last_active"]=TODAY
 db.setdefault("activity",{}); db["activity"][TODAY]=db["activity"].get(TODAY,0)+1; save()
def due_words():
 out=[]
 for w in db["words"]:
  try:
   if date.fromisoformat(w.get("due",TODAY))<=date.today(): out.append(w)
  except Exception: out.append(w)
 return out
def generate(word,meaning,lang,category):
 key=os.getenv("GEMINI_API_KEY","").strip()
 try: key=key or st.secrets.get("GEMINI_API_KEY","").strip()
 except Exception: pass
 if key and genai:
  try:
   client=genai.Client(api_key=key)
   prompt=f"Language: {lang}. Word: {word}. Meaning: {meaning}. Category: {category}. Return valid JSON only with keys examples (two short sentences) and memory_tip (one memorable tip)."
   raw=client.models.generate_content(model="gemini-2.0-flash",contents=prompt).text.strip().replace("```json","").replace("```","").strip()
   obj=json.loads(raw)
   if len(obj["examples"])>=2: return {"examples":obj["examples"][:2],"memory_tip":obj["memory_tip"]},True
  except Exception as e: st.warning(f"Gemini unavailable: {e}")
 return {"examples":[f"I learned the word '{word}' today.",f"The word '{word}' is related to {meaning.lower()}."],"memory_tip":f"Connect '{word}' with '{meaning}'. Say it aloud and create your own sentence."},False
def add_word(g):
 db["words"].append({"id":str(uuid.uuid4())[:8],"word":g["word"],"meaning":g["meaning"],"language":g["language"],"category":g["category"],"examples":g["content"]["examples"],"memory_tip":g["content"]["memory_tip"],"created":TODAY,"due":TODAY,"interval":0,"reps":0,"ease":2.5,"right":0,"wrong":0}); save()
def review(w,ok):
 if ok:
  w["right"]+=1; w["reps"]+=1; w["interval"]=1 if w["reps"]==1 else 3 if w["reps"]==2 else max(1,round(w["interval"]*w["ease"])); w["ease"]=min(3,w["ease"]+.1); w["due"]=(date.today()+timedelta(days=w["interval"])).isoformat()
 else:
  w["wrong"]+=1; w["reps"]=0; w["interval"]=0; w["ease"]=max(1.3,w["ease"]-.2); w["due"]=TODAY
 db["reviews"].append({"date":TODAY,"word":w["word"],"correct":ok}); touch()
def speak(word,lang):
 if not gTTS: st.error("Install gTTS: pip install gTTS"); return
 codes={"English":"en","Hindi":"hi","Telugu":"te","Spanish":"es","French":"fr","German":"de","Japanese":"ja"}
 try:
  b=BytesIO(); gTTS(text=word,lang=codes.get(lang,"en")).write_to_fp(b); st.audio(b.getvalue(),format="audio/mp3")
 except Exception as e: st.warning(f"Audio unavailable: {e}")

pages=["🏠 Dashboard","✍️ Word Studio","🤖 AI Learning Coach","🧠 Smart Review","🔊 Pronunciation Lab","🎮 Daily Challenges","📚 My Dictionary","📊 Analytics","⚖️ Limitations & Solutions","⚙️ Settings"]
with st.sidebar:
 st.markdown("# LingoLift"); st.caption("LANGUAGE LEARNING COMPANION"); st.markdown("---")
 page=st.radio("YOUR LEARNING SPACE",pages); st.markdown("---")
 st.markdown("### 🎯 Daily goal"); db["daily_goal"]=st.number_input("Actions per day",1,100,int(db.get("daily_goal",8)))
 actions=db.get("activity",{}).get(TODAY,0); st.progress(min(actions/max(1,db["daily_goal"]),1)); st.caption(f"{actions} / {db['daily_goal']} actions")
 st.markdown(f"🔥 **{db.get('streak',0)} day streak**"); st.caption("DARK CHERRY · BABY PINK · ROSE GOLD"); save()
words=db["words"]; due=due_words(); reviews=db["reviews"]
accuracy=round(sum(r["correct"] for r in reviews)/len(reviews)*100) if reviews else 0
st.markdown("""<div class="hero"><div class="kicker">YOUR PERSONAL LANGUAGE LEARNING SPACE</div><div class="hero-title">Words today.<br><span>Confidence tomorrow.</span></div><div class="hero-copy">Build vocabulary, understand words in context, and remember them longer with AI-assisted learning and smart revision.</div></div>""",unsafe_allow_html=True)

if page=="🏠 Dashboard":
 st.markdown("## Welcome to your learning dashboard"); a,b,c,d=st.columns(4)
 a.metric("Words in library",len(words)); b.metric("Due to revise",len(due)); c.metric("Learning streak",f"{db['streak']} 🔥"); d.metric("Recall accuracy",f"{accuracy}%")
 l,r=st.columns([1.2,1])
 with l:
  st.markdown('<div class="panel"><div class="panel-label">DAILY MISSION</div><h3>Make today count ✨</h3>',unsafe_allow_html=True); st.progress(min(actions/max(1,db["daily_goal"]),1)); st.write(f"**{actions} / {db['daily_goal']}** learning actions"); st.caption("Add a word or complete a review to reach your goal."); st.markdown("</div>",unsafe_allow_html=True)
 with r:
  st.markdown('<div class="panel"><div class="panel-label">SMART REVISION</div><h3>Memory check 🧠</h3>',unsafe_allow_html=True); st.write(f"**{len(due)} words** ready for review."); st.caption("Difficult words return sooner."); st.markdown("</div>",unsafe_allow_html=True)
 st.markdown("### Quick access"); cols=st.columns(3)
 for col,title,desc in zip(cols,["✍️ Word Studio","🤖 AI Coach","📊 Analytics"],["Add words and meanings","Create examples and memory tips","Explore learning progress"]):
  with col: st.markdown(f'<div class="panel"><h4>{title}</h4><p class="muted">{desc}</p></div>',unsafe_allow_html=True)
 if words: st.dataframe(pd.DataFrame([{"Word":w["word"],"Meaning":w["meaning"],"Language":w["language"],"Category":w["category"]} for w in words[-6:][::-1]]),use_container_width=True,hide_index=True)
 else: st.info("Your dictionary is empty. Add your first word in Word Studio.")

elif page=="✍️ Word Studio":
 st.markdown("## Word Studio"); st.caption("Create vocabulary cards with meaning, category, examples and a memory tip.")
 x,y=st.columns(2)
 with x:
  lang=st.selectbox("Target language",["English","Hindi","Telugu","Spanish","French","German","Japanese","Other"]); word=st.text_input("Word or phrase",placeholder="e.g. Resilient"); meaning=st.text_area("Meaning",placeholder="Explain the meaning in your preferred language")
 with y:
  category=st.selectbox("Category",["Daily conversation","Academic","Business","Travel","Emotions","Technology","Phrasal verbs","Other"]); st.markdown('<div class="panel"><div class="panel-label">SMART TIP</div><h3>Make it memorable</h3><p class="muted">A short meaning, real example and personal memory trick help you retain vocabulary.</p></div>',unsafe_allow_html=True)
 if st.button("✨ Generate learning card",use_container_width=True):
  if not word.strip() or not meaning.strip(): st.warning("Enter both word and meaning.")
  elif any(w["word"].lower()==word.strip().lower() and w["language"]==lang for w in words): st.warning("Word already exists in this language.")
  else:
   with st.spinner("Preparing your word card..."):
    content,ai=generate(word.strip(),meaning.strip(),lang,category); st.session_state.generated={"word":word.strip(),"meaning":meaning.strip(),"language":lang,"category":category,"content":content,"ai":ai}
 g=st.session_state.generated
 if g:
  st.markdown('<div class="panel"><div class="panel-label">WORD CARD PREVIEW</div>',unsafe_allow_html=True); st.markdown(f'<div class="word-title">{g["word"]}</div>',unsafe_allow_html=True); st.write("**Meaning:** "+g["meaning"])
  for i,e in enumerate(g["content"]["examples"],1): st.write(f"**Example {i}:** {e}")
  st.markdown(f'<div class="tip">💡 <b>Memory tip:</b> {g["content"]["memory_tip"]}</div>',unsafe_allow_html=True); st.caption("Gemini generated" if g["ai"] else "Local fallback sample")
  if st.button("＋ Save to my dictionary",type="primary",use_container_width=True): add_word(g); touch(); st.session_state.generated=None; st.success("Word saved!"); st.rerun()
  st.markdown("</div>",unsafe_allow_html=True)

elif page=="🤖 AI Learning Coach":
 st.markdown("## AI Learning Coach"); st.caption("Refresh examples and memory tricks for words in your personal dictionary.")
 if not words: st.info("Add words first.")
 else:
  w=st.selectbox("Choose a word",words,format_func=lambda x:f"{x['word']} — {x['meaning']}")
  if st.button("Ask my AI coach",use_container_width=True):
   content,ai=generate(w["word"],w["meaning"],w["language"],w["category"]); st.markdown('<div class="panel"><div class="panel-label">COACH RESPONSE</div><h3>Let us make this word stick.</h3>',unsafe_allow_html=True)
   for i,e in enumerate(content["examples"],1): st.write(f"**Example {i}:** {e}")
   st.markdown(f'<div class="tip">💡 {content["memory_tip"]}</div></div>',unsafe_allow_html=True)
   if not ai: st.info("Gemini is not connected, so sample fallback content is shown.")
  with st.expander("Show saved examples"):
   for e in w["examples"]: st.write("• "+e)
   st.info(w["memory_tip"])

elif page=="🧠 Smart Review":
 st.markdown("## Smart Review Arena"); st.caption("Recall the meaning before revealing it. Difficult words return sooner.")
 if not words: st.info("Add vocabulary first.")
 else:
  if not st.session_state.queue:
   if due:
    st.session_state.queue=[w["id"] for w in due]; st.session_state.qidx=0; st.session_state.score=[0,0]
   else: st.success("No words are due right now.")
  ids=st.session_state.queue; idx=st.session_state.qidx
  if ids and idx<len(ids):
   w=next((x for x in words if x["id"]==ids[idx]),None)
   if w:
    st.progress((idx+1)/len(ids)); st.caption(f"CARD {idx+1} OF {len(ids)}"); st.markdown('<div class="panel"><div class="panel-label">WHAT DOES THIS WORD MEAN?</div>',unsafe_allow_html=True); st.markdown(f'<div class="word-title">{w["word"]}</div>',unsafe_allow_html=True)
    if not st.session_state.revealed:
     if st.button("Reveal meaning",use_container_width=True): st.session_state.revealed=True; st.rerun()
    else:
     st.markdown("### "+w["meaning"])
     for i,e in enumerate(w["examples"],1): st.write(f"**Example {i}:** {e}")
     st.info("💡 "+w["memory_tip"]); p,q=st.columns(2)
     with p:
      if st.button("💗 I remembered",use_container_width=True): review(w,True); st.session_state.score[0]+=1; st.session_state.score[1]+=1; st.session_state.qidx+=1; st.session_state.revealed=False; st.rerun()
     with q:
      if st.button("↻ Need more practice",use_container_width=True):
       review(w,False); st.session_state.score[1]+=1; rest=ids[idx+1:]
       if w["id"] not in rest: rest.insert(min(1,len(rest)),w["id"])
       st.session_state.queue=ids[:idx+1]+rest; st.session_state.qidx+=1; st.session_state.revealed=False; st.rerun()
    st.markdown("</div>",unsafe_allow_html=True)
  elif ids and idx>=len(ids):
   st.balloons(); st.success(f"Session complete: {st.session_state.score[0]} remembered out of {st.session_state.score[1]} first attempts.")
   if st.button("Start another review",type="primary"): st.session_state.queue=[]; st.session_state.qidx=0; st.rerun()
 st.markdown("### How the schedule works"); st.write("Correct recall increases intervals (1 day, 3 days, then multiplied by an ease factor). Incorrect recall resets the interval and brings the word back sooner.")

elif page=="🔊 Pronunciation Lab":
 st.markdown("## Pronunciation Lab")
 if not words: st.info("Save a word to use the pronunciation lab.")
 else:
  w=st.selectbox("Select word",words,format_func=lambda x:f"{x['word']} ({x['language']})")
  st.markdown(f'<div class="panel"><div class="panel-label">LISTEN AND REPEAT</div><div class="word-title">{w["word"]}</div><p>{w["meaning"]}</p></div>',unsafe_allow_html=True)
  if st.button("🔊 Play pronunciation",use_container_width=True): speak(w["word"],w["language"])
  st.caption("gTTS requires internet and does not grade your accent or pronunciation.")
 st.markdown("### Four-step speaking routine"); st.write("1. Listen carefully. 2. Repeat slowly. 3. Use the word in a sentence. 4. Practise again.")

elif page=="🎮 Daily Challenges":
 st.markdown("## Daily Challenge Zone")
 challenges=[("🌷 First word","Add one word today",any(w["created"]==TODAY for w in words)),("🧠 Memory maker","Complete one review today",any(r["date"]==TODAY for r in reviews)),("🔥 Daily rhythm","Reach your daily action goal",actions>=db["daily_goal"]),("📚 Collector","Save at least five words",len(words)>=5),("💬 Example explorer","Build a dictionary of three words",len(words)>=3)]
 for title,desc,done in challenges:
  with st.container(border=True):
   a,b=st.columns([4,1])
   with a: st.markdown("### "+title); st.write(desc)
   with b: st.markdown("### "+("✅" if done else "🔒")); st.caption("Completed" if done else "In progress")
 st.info("Consistency beats cramming. Five minutes every day is a good start.")

elif page=="📚 My Dictionary":
 st.markdown("## My Personal Dictionary")
 if not words: st.info("No saved words yet.")
 else:
  search=st.text_input("Search words or meanings"); filt=st.selectbox("Filter by language",["All"]+sorted(set(w["language"] for w in words)))
  found=[w for w in words if (search.lower() in w["word"].lower() or search.lower() in w["meaning"].lower() or search.lower() in w["category"].lower()) and (filt=="All" or w["language"]==filt)]
  for w in found:
   with st.expander(f"{w['word']} · {w['language']} · {w['category']}"):
    st.write("**Meaning:** "+w["meaning"])
    for e in w["examples"]: st.write("• "+e)
    st.info(w["memory_tip"]); st.caption(f"Next review: {w['due']} · Remembered: {w['right']} · Missed: {w['wrong']}")
    x,y=st.columns(2)
    with x:
     if st.button("🔊 Pronounce",key="s"+w["id"]): speak(w["word"],w["language"])
    with y:
     if st.button("🗑 Delete",key="d"+w["id"]): db["words"]=[z for z in db["words"] if z["id"]!=w["id"]]; save(); st.rerun()
  st.caption(f"{len(found)} of {len(words)} words")
  st.download_button("⬇ Export JSON backup",json.dumps(db,indent=2,ensure_ascii=False),file_name="lingolift_backup.json",mime="application/json")
  csv=pd.DataFrame([{"word":w["word"],"meaning":w["meaning"],"language":w["language"],"category":w["category"],"due":w["due"]} for w in words]).to_csv(index=False)
  st.download_button("⬇ Export CSV",csv,file_name="lingolift_words.csv",mime="text/csv")

elif page=="📊 Analytics":
 st.markdown("## Learning Analytics"); a,b,c=st.columns(3); a.metric("Vocabulary size",len(words)); b.metric("Reviews",len(reviews)); c.metric("Accuracy",f"{accuracy}%")
 st.markdown("### Learning activity · last 14 days"); days=[date.today()-timedelta(days=i) for i in range(13,-1,-1)]
 df=pd.DataFrame({"Day":[x.strftime("%d %b") for x in days],"Actions":[db["activity"].get(x.isoformat(),0) for x in days]})
 chart=alt.Chart(df).mark_bar(cornerRadiusTopLeft=7,cornerRadiusTopRight=7,color="#f08eae").encode(x=alt.X("Day:N",sort=None,axis=alt.Axis(labelColor="#e7bdca",title=None,labelAngle=0)),y=alt.Y("Actions:Q",axis=alt.Axis(labelColor="#e7bdca",title=None,gridColor="#593444")),tooltip=["Day","Actions"]).properties(height=280,background="transparent").configure_view(strokeOpacity=0)
 st.altair_chart(chart,use_container_width=True)
 if words:
  st.markdown("### Vocabulary by category"); cat=pd.DataFrame([{"Category":k,"Words":v} for k,v in pd.Series([w["category"] for w in words]).value_counts().items()])
  pie=alt.Chart(cat).mark_arc(innerRadius=60).encode(theta="Words:Q",color=alt.Color("Category:N",scale=alt.Scale(range=["#f08eae","#b83c61","#ffc4d6","#a65a78","#e6a1b5","#7e344f"])),tooltip=["Category","Words"]).properties(height=290,background="transparent").configure_view(strokeOpacity=0); st.altair_chart(pie,use_container_width=True)
 if reviews:
  hist=pd.DataFrame(reviews[-25:][::-1]); hist["Result"]=hist["correct"].map({True:"Remembered",False:"Needs practice"}); st.dataframe(hist[["date","word","Result"]],use_container_width=True,hide_index=True)
 else: st.info("Review history appears after your first quiz.")

elif page=="⚖️ Limitations & Solutions":
 st.markdown("## Limitations & Improvement Centre"); st.caption("This page makes the project's current limitations transparent and presents practical future improvements.")
 st.markdown('<div class="panel"><div class="panel-label">TRANSPARENT PRODUCT DESIGN</div><h3>Know the limits. Plan the next upgrade.</h3><p class="muted">A good project explains what it can do and what should improve next.</p></div>',unsafe_allow_html=True)
 items=[("🌐 Internet needed for AI and audio","Gemini and gTTS need internet. The local dictionary and fallback examples still work without Gemini.","Add offline text-to-speech and a local AI model."),("🔑 Gemini API key setup","AI-generated content needs a valid API key. Without it, sample fallback content is used.","Add secure hosted API access and key management."),("🗣️ No pronunciation scoring","gTTS plays a model voice but does not evaluate learner speech.","Add speech recognition and pronunciation assessment."),("📁 Local JSON storage","Data stays on this device and is not synced between devices.","Use SQLite and optional cloud backup."),("🧠 Simplified revision algorithm","The scheduler is an educational SM-2-inspired simplification.","Personalize intervals using learner performance."),("🌍 Language support varies","Audio availability and AI quality can differ by language and dialect.","Add dialect choices and native-speaker reviewed content."),("🔐 Single-user prototype","There are no login accounts or teacher dashboards.","Add secure accounts, roles and privacy controls.")]
 for title,problem,solution in items:
  with st.expander(title):
   st.markdown("**Current limitation**"); st.write(problem); st.markdown("**Proposed solution**"); st.success(solution)
 st.markdown("### Future development roadmap")
 for ver,desc in [("Version 1.0","Vocabulary, Gemini examples, spaced repetition, charts and audio."),("Version 2.0","Offline mode, speech recognition and pronunciation feedback."),("Version 3.0","User accounts, cloud sync, adaptive learning and teacher dashboard.")]:
  st.markdown(f'<div class="panel"><div class="panel-label">{ver}</div><p>{desc}</p></div>',unsafe_allow_html=True)

elif page=="⚙️ Settings":
 st.markdown("## Settings & Data Management"); goal=st.slider("Daily learning target",1,30,int(db["daily_goal"]))
 if goal!=db["daily_goal"]: db["daily_goal"]=goal; save(); st.success("Goal updated.")
 st.download_button("⬇ Download complete backup",json.dumps(db,indent=2,ensure_ascii=False),file_name="lingolift_full_backup.json",mime="application/json")
 st.markdown("### Project information"); st.write("**Title:** Language Learning Companion"); st.write("**Application:** LingoLift"); st.write("**Technologies:** Python, Streamlit, Gemini API, gTTS, Pandas, Altair and JSON.")
 st.warning("Reset deletes all vocabulary and review history in this local project.")
 confirm=st.checkbox("I understand that reset deletes my saved data.")
 if st.button("Reset all learning data",disabled=not confirm):
  st.session_state.db=blank(); db=st.session_state.db; save(); st.session_state.generated=None; st.session_state.queue=[]; st.rerun()

st.markdown("<footer>LINGOLIFT | LANGUAGE LEARNING COMPANION | LEARN · PRACTISE · REMEMBER</footer>",unsafe_allow_html=True)
