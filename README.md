# Acoustic sleep-apnea screening with ESP32

A school research project that listens to breathing and snoring sounds during sleep
and flags **suspected** breathing pauses (apneas).

> ⚠️ **Not a medical device.** The "index" it reports is an acoustic estimate, not a medical AHI.
> Anyone worried about sleep apnea should see a doctor.

![Example night](example_night_plot.png)

## How it works

1. An **INMP441** I2S microphone on an **ESP32** streams 16 kHz / 16-bit audio to the PC over USB serial.
2. `snore_monitor.py` splits the audio into 50 ms frames and tracks loudness against the background-noise floor.
3. Sounds louder than the floor become *events*; loud, low-frequency events (< 800 Hz) are *snores*.
4. A silence of 10–90 s after regular breathing, ended by a clearly louder or longer recovery breath, is counted as a *suspected apnea*.
5. The result is a CSV of events, a CSV of suspected apneas, a summary and a plot of the night.

Details of the algorithm are in the docstring at the top of `snore_monitor.py`.

## Hardware

| INMP441 | ESP32   |
|---------|---------|
| VDD     | 3.3V    |
| GND     | GND     |
| SCK     | GPIO 14 |
| WS      | GPIO 15 |
| SD      | GPIO 32 |
| L/R     | GND     |

Upload `esp32_mic_stream/esp32_mic_stream.ino` with the Arduino IDE (Arduino-ESP32 core 2.x / 3.x).
Close the Arduino Serial Monitor before running the Python scripts — it blocks the port.

## Project structure

| File | What it does |
|------|--------------|
| `esp32_mic_stream/esp32_mic_stream.ino` | ESP32 firmware: INMP441 mic → USB serial (16 kHz, 16-bit) |
| `snore_monitor.py` | Main analysis: live (ESP32 or laptop mic) or offline WAV |
| `make_test_audio.py` | Builds a synthetic night with known apneas (+ `ground_truth.csv`) |
| `score_test.py` | Compares detections with the ground truth |
| `quick_test.py` | 30-second guided live test (snore, hold breath, loud snore) |
| `spectrum_plot.py` | Spectrogram, spectra and loudness-vs-noise graphs of a recording |
| `mic_check.py` | Quick check that the ESP32 + mic are sending sound |
| `control_panel.py` | One menu to run every stage (open in IDLE, press F5) |
| `run_demo.py` | Runs the whole no-hardware demo in one go |
| `setup_windows.bat` | Windows setup: creates `.venv` and installs the libraries |
| `example_night_plot.png` | Example output |

## Setup

**Windows:** double-click `setup_windows.bat`.

**Any OS (manual):**
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

**1. Test without hardware** (or just run `python run_demo.py`):
```bash
python make_test_audio.py --minutes 20 --apneas 12
python snore_monitor.py --wav test_night.wav --out results_test
python score_test.py ground_truth.csv results_test/apneas.csv
```

**2. Live with the ESP32:**
```bash
python mic_check.py                              # check the mic first (set PORT inside)
python snore_monitor.py --port COM5 --out night1 # Linux/Mac: --port /dev/ttyUSB0
```

**3. Live with the laptop mic (no ESP32):**
```bash
python snore_monitor.py --mic --out night1
```

**4. Detailed graphs of a recording:**
```bash
python spectrum_plot.py night1/recording.wav --out night1
```

Outputs in the `--out` folder: `recording.wav`, `events.csv`, `apneas.csv`, `summary.txt`, `night_plot.png`.
Recordings and results are not stored in the repository (see `.gitignore`).

---

<div dir="rtl">

# הסבר מדעי ורפואי (בעברית)

חומר לתלמידי כיתה י"ב: מה קורה בגוף בזמן דום נשימה בשינה, איך הפרויקט מזהה אותו מהקול, ואיך לעבוד עם הקוד.

> ⚠️ **זה פרויקט מחקר בית-ספרי ולא מכשיר רפואי.** מי שמוטרד מדום נשימה צריך לפנות לרופא.

## מה זה דום נשימה בשינה

דום נשימה בשינה (Sleep Apnea) הוא מצב שבו הנשימה נעצרת שוב ושוב בזמן השינה, כל פעם ל-10 שניות או יותר. אצל חולים קשים זה קורה יותר מ-30 פעמים בשעה, כלומר מאות פעמים בלילה, ובדרך כלל האדם עצמו לא יודע על כך.

יש שני סוגים עיקריים:

- **דום נשימה חסימתי (OSA):** המוח שולח פקודה לנשום ושרירי החזה מנסים, אבל דרכי האוויר העליונות בגרון קורסות ונחסמות. זה הסוג הנפוץ ביותר, והוא קשור מאוד לנחירות.
- **דום נשימה מרכזי (CSA):** מרכז הנשימה בגזע המוח לא שולח פקודה לנשום, ולכן אין תנועת נשימה בכלל. הסוג הזה נדיר יותר.

**היפופניאה (Hypopnea)** היא נשימה שנחלשת מאוד (ירידה של 30% או יותר בזרימת האוויר) בלי להיעצר לגמרי, יחד עם ירידה בחמצן או יקיצה.

**כמה זה נפוץ?** לפי הערכה עולמית מ-2019, כ-936 מיליון מבוגרים בגילאי 30 עד 69 סובלים מדום נשימה חסימתי ברמה קלה ומעלה, וכ-425 מיליון מהם ברמה בינונית עד חמורה (Benjafield ועמיתיו). רוב החולים לא אובחנו.

## מה קורה בגוף בזמן הפסקת נשימה

כל הפסקת נשימה חסימתית היא מחזור של ארבעה שלבים. השלב האחרון, נשימת ההתאוששות הרועשת, הוא בדיוק מה שהפרויקט מחפש בהקלטה.

```mermaid
flowchart LR
    A["1. הגרון נסגר<br/>שרירי הגרון נרפים בשינה"] --> B["2. החמצן בדם יורד<br/>ריכוז ה-CO2 עולה"]
    B --> C["3. המוח מתעורר<br/>יקיצה קצרה של שניות"]
    C --> D["4. נשימת התאוששות<br/>נחרה רועשת: מה שהפרויקט מזהה"]
    D -- "נרדם שוב" --> A
```

1. **דרכי האוויר נסגרות.** בגרון אין שלד קשיח, והצינור מוחזק פתוח בעיקר על ידי שרירים, כמו שריר הלשון. בשינה, ובמיוחד בשלב החלום (REM), הטונוס שלהם יורד. אצל אנשים עם גרון צר (עודף משקל, שקדים גדולים, שכיבה על הגב) הלחץ השלילי בשאיפה גורם לדפנות להיצמד. **נחירה** היא שלב הביניים: הצינור לא נסגר לגמרי, והאוויר שעובר במעבר צר מרטיט את החך הרך. לכן הנחירה היא צליל בתדר נמוך, בעיקר מתחת ל-800 הרץ.
2. **גזי הדם משתנים.** ריכוז החמצן בדם יורד (היפוקסמיה) וריכוז ה-CO2 עולה (היפרקפניה). הסרעפת ממשיכה להתכווץ נגד צינור סגור, וזה יוצר לחץ שלילי גדול בבית החזה שמושך על הלב.
3. **המוח מתעורר.** קולטנים כימיים מזהים את השינוי בגזי הדם ומפעילים את מערכת העצבים הסימפתטית ("הילחם או ברח"). התוצאה היא יקיצה קצרה שהאדם לא זוכר, והשרירים פותחים את הגרון.
4. **נשימת התאוששות.** מגיעה נשימה עמוקה ורועשת: נחרה או "גניחה". דופק הלב ולחץ הדם קופצים. אחרי כמה נשימות האדם נרדם שוב והמחזור מתחיל מחדש.

**למה זה מזיק לאורך זמן:** השינה מקוטעת, ולכן מופיעים עייפות ונמנום ביום וירידה בריכוז. יש קשר ליתר לחץ דם, להפרעות קצב, לאי-ספיקת לב, לשבץ ולסוכרת מסוג 2.

## אבחון וטיפול

האבחון מבוסס על **מדד AHI**: מספר האפניאות וההיפופניאות לשעת שינה.

| AHI (אירועים לשעה) | חומרה אצל מבוגרים |
| --- | --- |
| פחות מ-5 | תקין |
| 5 עד 15 | קל |
| 15 עד 30 | בינוני |
| 30 ומעלה | חמור |

**בדיקת שינה (פוליסומנוגרפיה)** היא שיטת הייחוס. הנבדק ישן לילה במעבדת שינה, ומודדים בו במקביל גלי מוח, זרימת אוויר, תנועת בית החזה, רוויית חמצן, אק"ג ונחירות.

**טיפולים עיקריים:** מכשיר CPAP (מסכה שמזרימה אוויר בלחץ ומחזיקה את הגרון פתוח), ירידה במשקל, שינה על הצד, התקן דנטלי וניתוח.

## איך הפרויקט מזהה הפסקות נשימה מהקול

הפרויקט לא מודד חמצן ולא גלי מוח. הוא מקשיב רק לצלילים, ומחפש את "החתימה הקולית" של מחזור האפניאה.

| מה קורה בגוף | מה המיקרופון שומע | הכלל בקוד (`snore_monitor.py`) |
| --- | --- | --- |
| חדר שקט | רעש רקע | רצפת רעש = האחוזון ה-10 של העוצמה ב-60 השניות האחרונות |
| נשימה רגילה | צליל מעל הרעש | אירוע קול = 6 dB לפחות מעל הרצפה, 0.25 שניות לפחות |
| נחירה | צליל חזק ונמוך | 15 dB לפחות מעל הרצפה, ורוב האנרגיה מתחת ל-800 הרץ |
| דרכי האוויר נסגרות | שקט פתאומי | 10 עד 90 שניות בלי צליל, אחרי 3 נשימות לפחות ב-30 השניות שלפני |
| נשימת התאוששות | נחרה רועשת | חזקה ב-6 dB לפחות, או ארוכה פי 1.5, מהנשימות שלפני |

בסוף הלילה מחושב **מדד אקוסטי**: אפניאות חשודות לשעה. הוא דומה ל-AHI ברעיון, אבל הוא לא AHI.

**מגבלות:** אין מדידת חמצן וגלי מוח. נשימה שקטה עלולה להיראות כמו שקט. רעשים בחדר יכולים להירשם כנשימות. אין הבחנה בין סוג חסימתי למרכזי. והבדיקה נעשתה בעיקר על קול מלאכותי.

## הורדה, הרצה והשוואה

1. בעמוד הזה לוחצים על הכפתור הירוק **Code** ואז **Download ZIP**, ומחלצים לתיקייה.
2. מתקינים Python 3 מ-python.org (מסמנים "Add Python to PATH").
3. לוחצים פעמיים על `setup_windows.bat`.
4. פותחים את `run_demo.py` ב-IDLE ולוחצים F5. הדמו בונה "לילה" של 20 דקות עם 12 הפסקות ידועות, מנתח אותו ופותח את תיקיית התוצאות.

קבצי הקול והתוצאות לא נמצאים ב-GitHub כי הם גדולים. הדמו יוצר אותם מחדש.

**מה משווים:**

- את הגרף `results_test/night_plot.png` מול הגרף בראש העמוד.
- את מה שהתוכנה מצאה מול האמת: `score_test.py` מדפיס רגישות (כמה מההפסקות האמיתיות נמצאו) ודיוק (כמה מהזיהויים נכונים). בהרצה שלנו יצאו 12/12 בשניהם.
- את המדד האקוסטי מול טבלת ה-AHI: 12 הפסקות ב-20 דקות הן 36 לשעה, כלומר בטווח "חמור".
- שתי גרסאות של הקוד: משנים פרמטר אחד ב-`snore_monitor.py`, מריצים שוב ומשווים.

## שאלות ומשימות חקר

1. למה דרכי האוויר נסגרות בשינה ולא בערות?
2. למה המוח מגיב דווקא לעליית CO2 יותר מאשר לירידת חמצן?
3. למה המיקרופון מתקשה להבחין בין דום נשימה חסימתי למרכזי?
4. שנו את מספר ההפסקות: `python make_test_audio.py --minutes 30 --apneas 5`, וחשבו את המדד בעצמכם לפני שתראו את התוצאה.
5. שנו את `PAUSE_MIN_S` מ-10 ל-20 שניות. כמה הפסקות נעלמו?
6. הריצו `python spectrum_plot.py test_night.wav --start 50 --end 90` וזהו בספקטרוגרמה נחירה, שקט ונשימת התאוששות.
7. הריצו `quick_test.py` עם מיקרופון המחשב. עצירת נשימה רק בישיבה, ומפסיקים מיד אם מרגישים לא בנוח.

## מאמרים לקריאה

| מאמר | כתב עת | למה לקרוא |
| --- | --- | --- |
| [Ben-Israel, Tarasiuk, Zigel. Obstructive apnea hypopnea index estimation by analysis of nocturnal snoring signals in adults](https://pmc.ncbi.nlm.nih.gov/articles/PMC3413808) | SLEEP, 2012 | המחקר הקרוב ביותר לפרויקט: הערכת AHI מנחירות בלבד (אוניברסיטת בן-גוריון) |
| [Dafna, Tarasiuk, Zigel. Automatic detection of whole night snoring events using non-contact microphone](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3877189/) | PLoS ONE, 2013 | זיהוי אוטומטי של נחירות עם למידת מכונה |
| [Dempsey et al. Pathophysiology of sleep apnea](https://pmc.ncbi.nlm.nih.gov/articles/3970937/) | Physiological Reviews, 2010 | סקירה מקיפה של הפיזיולוגיה |
| [Berry et al. Rules for scoring respiratory events in sleep](https://pmc.ncbi.nlm.nih.gov/articles/PMC3459210/) | J Clin Sleep Med, 2012 | ההגדרות הרשמיות של אפניאה והיפופניאה |
| [Benjafield et al. Estimation of the global prevalence and burden of obstructive sleep apnoea](https://pubmed.ncbi.nlm.nih.gov/31300334/) | Lancet Respir Med, 2019 | הערכת השכיחות העולמית (הערכה ממודלת, במימון יצרנית מכשירי CPAP) |
| [Sullivan et al. Reversal of obstructive sleep apnoea by CPAP applied through the nares](https://pubmed.ncbi.nlm.nih.gov/6112294/) | The Lancet, 1981 | המאמר שהמציא את טיפול ה-CPAP |

</div>
