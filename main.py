import flet as ft
import pandas as pd
import time, threading
from datetime import datetime
from pyquotex.stable_api import Quotex

def main(page: ft.Page):
    page.title = "Quotex Pro M1"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 16
    page.scroll = "adaptive"
    is_running, client, history = False, None, []

    email_in = ft.TextField(label="البريد الإلكتروني (Quotex)", border_radius=10)
    pass_in = ft.TextField(label="كلمة المرور", password=True, can_reveal_password=True, border_radius=10)
    min_score = ft.Dropdown(label="أقل نسبة تحقق للإشارة", value="70", options=[
        ft.dropdown.Option("55", "55% (فرص متوسطة)"),
        ft.dropdown.Option("70", "70% (فرص قوية - موصى به)"),
        ft.dropdown.Option("85", "85% (فرص ذهبية فقط)")
    ], border_radius=10)
    filter_sw = ft.Switch(label="حظر السوق المتذبذب/الميت", value=True, active_color=ft.colors.CYAN_400)

    assets = ["EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDCAD_otc", "EURJPY_otc", "EURUSD", "GBPUSD"]
    cbs = [ft.Checkbox(label=a, value=(i < 3)) for i, a in enumerate(assets)]
    status_txt = ft.Text("الحالة: متوقف ⏸️", size=14, color=ft.colors.AMBER_400, weight="bold")
    timer_txt = ft.Text("التوقيت: --:--:--", size=13, color=ft.colors.GREY_300)
    hist_col = ft.Column(spacing=4)

    card = ft.Container(
        content=ft.Column([
            ft.Text("📡 في انتظار الفحص عند الثانية 40...", size=15, weight="bold"),
            ft.Text("تحليل الشموع اليابانية + المؤشرات قبل 20 ثانية", size=12, color=ft.colors.GREY_300)
        ]), padding=16, border_radius=12, bgcolor=ft.colors.BLUE_GREY_900, width=float("inf")
    )
    beep = ft.Audio(src="https://google.com", autoplay=False)
    page.overlay.append(beep)

    def get_candle(df):
        c, p = df.iloc[-1], df.iloc[-2]
        body, full = abs(c['close'] - c['open']), c['high'] - c['low']
        if full == 0: return "NONE", "شمعة عادية"
        up_w = c['high'] - max(c['open'], c['close'])
        lo_w = min(c['open'], c['close']) - c['low']
        p_body = abs(p['close'] - p['open'])
        if p['close'] < p['open'] and c['close'] > c['open'] and c['close'] > p['open'] and body > p_body:
            return "CALL", "ابتلاع شرائي (Engulfing)"
        if p['close'] > p['open'] and c['close'] < c['open'] and c['close'] < p['open'] and body > p_body:
            return "PUT", "ابتلاع بيعي (Engulfing)"
        if lo_w >= body * 2 and up_w <= body * 0.5: return "CALL", "مطرقة (Hammer)"
        if up_w >= body * 2 and lo_w <= body * 0.5: return "PUT", "شهاب (Shooting Star)"
        if lo_w > full * 0.55: return "CALL", "ذيل رفض سفلي"
        if up_w > full * 0.55: return "PUT", "ذيل رفض علوي"
        return "NONE", "شمعة عادية"

    def analyze(df):
        for s in (9, 21, 50) : df[f'e{s}'] = df['close'].ewm(span=s, adjust=False).mean()
        d = df['close'].diff()
        df['rsi'] = 100 - (100 / (1 + (d.where(d > 0, 0).rolling(7).mean() / (-d.where(d < 0, 0)).rolling(7).mean())))
        sma, std = df['close'].rolling(20).mean(), df['close'].rolling(20).std()
        df['bb_u'], df['bb_l'] = sma + std * 2, sma - std * 2
        df['rng'] = df['high'] - df['low']
        last = df.iloc[-1]
        cd, cn = get_candle(df)

        if last['rng'] < df['rng'].tail(15).mean() * 0.35: ms, bad = "سوق ميت 💤", True
        elif last['close'] > last['e50'] and last['e9'] > last['e21']: ms, bad = "صاعد 📈", False
        elif last['close'] < last['e50'] and last['e9'] < last['e21']: ms, bad = "هابط 📉", False
        else: ms, bad = "متذبذب ↔️", True

        if filter_sw.value and bad and cd == "NONE": return "SKIP", 0, ms, cn, []

        cs, cr = 0, []
        if cd == "CALL": cs += 25; cr.append(cn)
        if last['low'] <= last['bb_l']: cs += 20; cr.append("Bollinger سفلي")
        if last['rsi'] < 35: cs += 15; cr.append(f"RSI {last['rsi']:.0f}")
        if last['close'] > last['e50']: cs += 15; cr.append("فوق EMA50")
        if last['e9'] > last['e21']: cs += 15; cr.append("تقاطع EMA")
        if last['close'] > last['open']: cs += 10; cr.append("شمعة خضراء")

        ps, pr = 0, []
        if cd == "PUT": ps += 25; pr.append(cn)
        if last['high'] >= last['bb_u']: ps += 20; pr.append("Bollinger علوي")
        if last['rsi'] > 65: ps += 15; pr.append(f"RSI {last['rsi']:.0f}")
        if last['close'] < last['e50']: ps += 15; pr.append("تحت EMA50")
        if last['e9'] < last['e21']: ps += 15; pr.append("تقاطع EMA")
        if last['close'] < last['open']: ps += 10; pr.append("شمعة حمراء")

        if cs > ps: return "CALL", min(cs, 100), ms, cn, cr
        if ps > cs: return "PUT", min(ps, 100), ms, cn, pr
        return "NEUTRAL", 0, ms, cn, []

    def loop():
        nonlocal is_running, client
        sel = [c.label for c in cbs if c.value]
        req, last_m = int(min_score.value), -1
        while is_running:
            now = datetime.now()
            timer_txt.value = f"⏱️ {now.strftime('%H:%M:%S')} | متبقي: {60 - now.second} ثانية"
            page.update()
            if 40 <= now.second <= 42 and now.minute != last_m:
                last_m = now.minute
                best, top = None, 0
                for a in sel:
                    if not is_running: break
                    try:
                        c = client.get_candles(a, time.time(), 60, 60)
                        if c and len(c) >= 50:
                            d, s, ms, cn, r = analyze(pd.DataFrame(c))
                            if d in ["CALL", "PUT"] and s >= req and s > top:
                                top, best = s, (a, d, s, ms, cn, r)
                    except Exception: pass
                if best:
                    a, d, s, ms, cn, r = best
                    card.bgcolor = ft.colors.GREEN_900 if d == "CALL" else ft.colors.RED_900
                    card.content = ft.Column([
                        ft.Text(f"{'🟢 صعود CALL' if d == 'CALL' else '🔴 هبوط PUT'} | {a} ({s}%)", size=18, weight="bold"),
                        ft.Text(f"🕯️ {cn} | 🧭 {ms}", size=13, color=ft.colors.CYAN_200),
                        ft.Text(f"✅ {' • '.join(r)}", size=11),
                        ft.Text(f"⚡ ادخل مع بداية الشمعة القادمة (بعد {60 - now.second}ث)!", size=12, color=ft.colors.AMBER_300)
                    ], spacing=3)
                    history.insert(0, f"[{now.strftime('%H:%M')}] {a} -> {d} ({s}%)")
                    if len(history) > 5: history.pop()
                    hist_col.controls = [ft.Text(i, size=12) for i in history]
                    beep.play()
                    page.update()
            time.sleep(0.5)

    def toggle(e):
        nonlocal is_running, client
        if not is_running:
            if not email_in.value or not pass_in.value:
                status_txt.value = "⚠️ أدخل الإيميل وكلمة المرور!"; page.update(); return
            status_txt.value = "⏳ جاري الاتصال..."; page.update()
            client = Quotex(email=email_in.value, password=pass_in.value)
            ok, msg = client.connect()
            if ok:
                is_running = True
                btn.text, btn.bgcolor = "🛑 إيقاف السكانر", ft.colors.RED_700
                status_txt.value, status_txt.color = "الحالة: متصل 🟢", ft.colors.GREEN_400
                threading.Thread(target=loop, daemon=True).start()
            else:
                status_txt.value, status_txt.color = f"❌ فشل: {msg}", ft.colors.RED_400
        else:
            is_running = False
            btn.text, btn.bgcolor = "🚀 تشغيل السكانر", ft.colors.CYAN_700
            status_txt.value, status_txt.color = "الحالة: متوقف ⏸️", ft.colors.AMBER_400
        page.update()

    btn = ft.ElevatedButton("🚀 تشغيل السكانر", on_click=toggle, bgcolor=ft.colors.CYAN_700, color=ft.colors.WHITE, height=48, width=float("inf"))
    page.add(ft.Text("⚡ Quotex Pro Scanner M1", size=22, weight="bold", color=ft.colors.CYAN_400), email_in, pass_in, min_score, filter_sw, ft.Row(cbs, wrap=True), btn, status_txt, timer_txt, card, ft.Text("📜 آخر الإشارات:", weight="bold"), hist_col)

ft.app(target=main)
