# LingoLift — Language Learning Companion Pro

## Ten pages
Dashboard, Word Studio, AI Learning Coach, Smart Review, Pronunciation Lab, Daily Challenges, My Dictionary, Analytics, Limitations & Solutions, Settings.

## Features
- Add words with meaning, language and category.
- Gemini generates two example sentences and a memory tip (optional API key).
- Local fallback content keeps the app usable without Gemini.
- Spaced repetition: correct recall increases intervals; incorrect recall returns the word sooner.
- Daily goal, streak, challenges and progress charts.
- Pronunciation playback with gTTS.
- Search, filter, delete and export JSON/CSV.
- In-app limitations and future improvement roadmap.
- JSON local storage.

## Install on Windows
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```
Open http://localhost:8501.

## Enable Gemini (optional)
PowerShell:
```powershell
$env:GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
streamlit run app.py
```
Never share your API key. Without a key, local fallback content is used.

## Notes
gTTS needs internet and does not grade pronunciation. Gemini output should be checked by the learner. JSON is local single-user storage. The revision scheduler is a simplified SM-2-inspired learning schedule.
