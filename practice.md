# practice.md - איך עובדים בריפו הזה

1. קרא את ה-ticket ונסח אותו במשפט אחד. לא ברור? עוצרים ושואלים.
2. כתוב תוכנית של 3-5 שורות וחכה לאישור.
3. פתח branch.
4. עשה את השינוי הקטן ביותר שעונה על ה-ticket.
5. הרץ `python -m pytest -q`. אם השתנו פרומפט, schema או מודל: גם `python -m evals.run --extractor claude --save`.
6. עדכן את spec.md, architecture.md או runbook.md אם ההתנהגות השתנתה.
7. commit עם מספר ה-ticket.
8. PR עם שלושת מספרי ה-gate.

באג שמצאת בדרך הוא ticket חדש, לא חלק מהשינוי.

## Gate
| מספר | סף |
|---|---|
| tests | 100% |
| eval pass rate | לא יורד מהשורה האחרונה ב-`evals/history.csv` של אותו מנוע, ו-0 טעויות שקטות ב-Claude |
| tokens per run | לא עולה ביותר מ-20% בלי סיבה כתובה |

## Definition of Done
- כלל חדש קיבל מספר R-xx ובדיקה משני צדי הגבול.
- הבדיקות עברו ב-CI.
- אדם קרא ואישר. סוכן לא סוגר ticket של עצמו.
- עד 3 משימות בעבודה ועד 3 בבדיקה.
