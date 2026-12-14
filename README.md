# סינון אקוסטי של דום נשימה בשינה עם ESP32

פרויקט מחקר בית-ספרי שמאזין לקולות נשימה ונחירה בזמן השינה
ומסמן הפסקות נשימה **חשודות** (דום נשימה, אפניאה).

> ⚠️ **זה לא מכשיר רפואי.** ה"מדד" שהמערכת מציגה הוא הערכה אקוסטית בלבד, ולא מדד AHI רפואי.
> מי שחושש שיש לו דום נשימה בשינה צריך לפנות לרופא.

![דוגמה ללילה](example_night_plot.png)

## איך זה עובד

1. מיקרופון I2S מדגם **INMP441** המחובר ל-**ESP32** שולח שמע ב-16 kHz / 16 ביט למחשב דרך USB טורי.
2. הסקריפט `snore_monitor.py` מחלק את השמע למסגרות של 50 מילישניות ועוקב אחרי עוצמת הקול ביחס לרמת רעש הרקע.
3. קולות חזקים מרעש הרקע הופכים ל*אירועים*; אירועים חזקים בתדר נמוך (מתחת ל-800 Hz) נחשבים ל*נחירות*.
4. שקט של 10–90 שניות אחרי נשימה סדירה, שמסתיים בנשימת התאוששות חזקה או ארוכה בבירור, נספר כ*דום נשימה חשוד*.
5. התוצאה: קובץ CSV של אירועים, קובץ CSV של דומי נשימה חשודים, סיכום וגרף של הלילה.

פירוט האלגוריתם נמצא בתיעוד (docstring) שבראש הקובץ `snore_monitor.py`.

## חומרה

| INMP441 | ESP32   |
|---------|---------|
| VDD     | 3.3V    |
| GND     | GND     |
| SCK     | GPIO 33 |
| WS      | GPIO 25 |
| SD      | GPIO 32 |
| L/R     | GND     |

יש לצרוב את `esp32_mic_stream/esp32_mic_stream.ino` בעזרת Arduino IDE (ליבת Arduino-ESP32 גרסה 2.x / 3.x).
סגרו את ה-Serial Monitor של Arduino לפני הרצת סקריפטי הפייתון — הוא תופס את הפורט.

## מבנה הפרויקט

| קובץ | מה הוא עושה |
|------|-------------|
| `esp32_mic_stream/esp32_mic_stream.ino` | קושחת ה-ESP32: מיקרופון INMP441 ← USB טורי (16 kHz, 16 ביט) |
| `snore_monitor.py` | הניתוח הראשי: בזמן אמת (ESP32 או מיקרופון המחשב) או מקובץ WAV |
| `make_test_audio.py` | יוצר לילה סינתטי עם דומי נשימה ידועים (וגם `ground_truth.csv`) |
| `score_test.py` | משווה את הזיהויים לאמת הידועה (ground truth) |
| `quick_test.py` | בדיקה חיה מודרכת של 30 שניות (נחירה, עצירת נשימה, נחירה חזקה) |
| `spectrum_plot.py` | ספקטרוגרמה, ספקטרום וגרפים של עוצמה מול רעש עבור הקלטה |
| `mic_check.py` | בדיקה מהירה שה-ESP32 והמיקרופון שולחים קול |
| `control_panel.py` | תפריט אחד להרצת כל השלבים (לפתוח ב-IDLE וללחוץ F5) |
| `run_demo.py` | מריץ את כל ההדגמה ללא חומרה בפעם אחת |
| `setup_windows.bat` | התקנה ב-Windows: יוצר `.venv` ומתקין את הספריות |
| `snore_pause_test/snore_pause_test.py` | בדיקה מקצה לקצה: מנגן ברמקולים נחירות ← הפסקה ← נחירות, מקליט במקביל ממיקרופון המחשב ומה-ESP32, ומשרטט גרף השוואה |
| `snore_pause_test/comparison_*.png` | תוצאות חמש הרצות של הבדיקה (בחמישית גם מיקרופון המחשב וגם ה-ESP32 זיהו את דום הנשימה) |
| `example_night_plot.png` | דוגמה לפלט |

## התקנה

**Windows:** לחיצה כפולה על `setup_windows.bat`.

**כל מערכת הפעלה (ידנית):**
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
```

## שימוש

**1. בדיקה ללא חומרה** (או פשוט להריץ `python run_demo.py`):
```bash
python make_test_audio.py --minutes 20 --apneas 12
python snore_monitor.py --wav test_night.wav --out results_test
python score_test.py ground_truth.csv results_test/apneas.csv
```

**2. בזמן אמת עם ה-ESP32:**
```bash
python mic_check.py                              # קודם בודקים את המיקרופון (להגדיר PORT בתוך הקובץ)
python snore_monitor.py --port COM3 --out night1 # Linux/Mac: --port /dev/ttyUSB0
```

**3. בזמן אמת עם מיקרופון המחשב (בלי ESP32):**
```bash
python snore_monitor.py --mic --out night1
```

**4. גרפים מפורטים של הקלטה:**
```bash
python spectrum_plot.py night1/recording.wav --out night1
```

**5. בדיקה מקצה לקצה: רמקול ← מיקרופון ← ESP32 ← ניתוח (30 שניות):**
```bash
python snore_pause_test/snore_pause_test.py              # ברירת מחדל: COM3
python snore_pause_test/snore_pause_test.py --port COM4
```
המחשב מנגן 3 נחירות, אחריהן כ-15 שניות של שקט (הפסקת נשימה) ונחירת התאוששות חזקה,
ומקליט באותו זמן ממיקרופון המחשב ומה-ESP32. בסוף נפתח `comparison.png` עם שורה לכל מקור.
אפשר להריץ אותה גם מהקונטרול פאנל: אפשרות **T**.
את מיקרופון המחשב הבדיקה מקליטה במצב גולמי (WASAPI exclusive), כי במצב הרגיל Windows מפעיל
ביטול הד וסינון רעשים, שמוחקים את מה שהמחשב עצמו מנגן ואת הנחירות.
המספר `r` בכותרת מראה עד כמה ההקלטה עוקבת אחרי הקובץ שהתנגן (1.00 = זהה, 0 = אין קשר).
כדי שזה יעבוד: החדר שקט, ומיקרופון ה-INMP441 צמוד לרמקול של המחשב.
התוצאות נשמרות ב-`snore_pause_test/results_<תאריך_שעה>/`.

הקבצים שנוצרים בתיקיית `--out`: `recording.wav`, `events.csv`, `apneas.csv`, `summary.txt`, `night_plot.png`.
ההקלטות והתוצאות לא נשמרות במאגר (ראו `.gitignore`).
