import flet as ft
import asyncio, json, time, websockets
from datetime import datetime

def main(page: ft.Page):
    page.title = "Quotex Pro M1"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 16
    page.scroll = "adaptive"

    running = False
    history = []
    candles_data = {}

    ssid_in = ft.TextField(label="رمز الجلسة (SSID من Quotex)", password=True, can_reveal_password=True, border_radius=10)
    min_score = ft.Dropdown(label="أقل نسبة تحقق للإشارة", value="70", options=[
        ft.dropdown.Option("55", "55% (فرص متوسطة)"),
        ft.dropdown.Option("70", "70% (فرص قوية - موصى به)"),
        ft.dropdown.Option("85", "85% (فرص ذهبية فقط)")
    ], border_radius=10)
    filter_sw = ft.Switch(label="حظر السوق المتذبذب/الميت", value=True, active_color=ft.Colors.CYAN_400)

    assets = ["EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDCAD_otc", "EURJPY_otc", "EURUSD", "GBPUSD"]
    cbs = [ft.Checkbox(label=a, value=(i < 3)) for i, a in enumerate(assets)]
    status_txt = ft.Text("الحالة: متوقف ⏸️", size=14, color=ft.Colors.AMBER_400, weight="bold")
    timer_txt = ft.Text("التوقيت: --:--:--", size=13, color=ft.Colors.GREY_300)
    hist_col = ft.Column(spacing=4)

    card = ft.Container(
        content=ft.Column([
            ft.Text("📡 في انتظار الفحص عند الثانية 40...", size=15, weight="bold"),
            ft.Text("تحليل الشموع اليابانية + المؤشرات قبل 20 ثانية", size=12, color=ft.Colors.GREY_300)
        ]), padding=16, border_radius=12, bgcolor=ft.Colors.BLUE_GREY_900, width=float("inf")
    )

    def ema(vals, p):
        k = 2 / (p + 1)
        e = vals[0]
        for v in vals[1:]: e = v * k + e * (1 - k)
        return e

    def calc_rsi(closes, p=7):
        if len(closes) <= p: return 50
        gains, losses = [], []
        for i in range(1, len(closes)):
            d = closes[i] - closes[i-1]
            gains.append(max(d, 0))
            losses.append(max(-d, 0))
        ag = sum(gains[-p:]) / p
        al = sum(losses[-p:]) / p
        return 100 if al == 0 else 100 - (100 / (1 + (ag / al)))

    def detect_candle(c, p):
        body = abs(c['c'] - c['o'])
        full = c['h'] - c['l']
        if full == 0: return "NONE", "شمعة عادية"
        up_w = c['h'] - max(c['o'], c['c'])
        lo_w = min(c['o'], c['c']) - c['l']
        p_body = abs(p['c'] - p['o'])
        if p['c'] < p['o'] and c['c'] > c['o'] and c['c'] > p['o'] and body > p_body:
            return "CALL", "ابتلاع شرائي (Engulfing)"
        if p['c'] > p['o'] and c['c'] < c['o'] and c['c'] < p['o'] and body > p_body:
            return "PUT", "ابتلاع بيعي (Engulfing)"
        if lo_w >= body * 2 and up_w <= body * 0.5: return "CALL", "مطرقة (Hammer)"
        if up_w >= body * 2 and lo_w <= body * 0.5: return "PUT", "شهاب (Shooting Star)"
        if lo_w > full * 0.55: return "CALL", "ذيل رفض سفلي"
        if up_w > full * 0.55: return "PUT", "ذيل رفض علوي"
        return "NONE", "شمعة عادية"

    def analyze(clist):
        closes = [x['c'] for x in clist]
        e9, e21, e50 = ema(closes[-20:], 9), ema(closes[-35:], 21), ema(closes[-55:], 50)
        rsi = calc_rsi(closes, 7)
        sma20 = sum(closes[-20:]) / 20
        std20 = (sum((x - sma20) ** 2 for x in closes[-20:]) / 20) ** 0.5
        bb_u, bb_l = sma20 + std20 * 2, sma20 - std20 * 2

        rngs = [x['h'] - x['l'] for x in clist[-15:]]
        avg_rng = sum(rngs) / len(rngs)
        last, prev = clist[-1], clist[-2]
        cd, cn = detect_candle(last, prev)

        if (last['h'] - last['l']) < avg_rng * 0.35: ms, bad = "سوق ميت 💤", True
        elif last['c'] > e50 and e9 > e21: ms, bad = "صاعد 📈", False
        elif last['c'] < e50 and e9 < e21: ms, bad = "هابط 📉", False
        else: ms, bad = "متذبذب ↔️", True

        if filter_sw.value and bad and cd == "NONE": return "SKIP", 0, ms, cn, []

        cs, cr = 0, []
        if cd == "CALL": cs += 25; cr.append(cn)
        if last['l'] <= bb_l: cs += 20; cr.append("Bollinger سفلي")
        if rsi < 35: cs += 15; cr.append(f"RSI {rsi:.0f}")
        if last['c'] > e50: cs += 15; cr.append("فوق EMA50")
        if e9 > e21: cs += 15; cr.append("تقاطع EMA")
        if last['c'] > last['o']: cs += 10; cr.append("شمعة خضراء")

        ps, pr = 0, []
        if cd == "PUT": ps += 25; pr.append(cn)
        if last['h'] >= bb_u: ps += 20; pr.append("Bollinger علوي")
        if rsi > 65: ps += 15; pr.append(f"RSI {rsi:.0f}")
        if last['c'] < e50: ps += 15; pr.append("تحت EMA50")
        if e9 < e21: ps += 15; pr.append("تقاطع EMA")
        if last['c'] < last['o']: ps += 10; pr.append("شمعة حمراء")

        if cs > ps: return "CALL", min(cs, 100), ms, cn, cr
        if ps > cs: return "PUT", min(ps, 100), ms, cn, pr
        return "NEUTRAL", 0, ms, cn, []

    async def ws_scanner():
        nonlocal running
        sel = [c.label for c in cbs if c.value]
        req = int(min_score.value)
        last_m = -1
        uri = "wss://https://qxbroker.com"

        try:
            async with websockets.connect(uri, origin="https://qxbroker.com") as ws:
                await ws.send('42["authorization",{"session":"' + ssid_in.value.strip() + '","isDemo":1,"tournamentId":0}]')
                status_txt.value, status_txt.color = "الحالة: متصل بالسيرفر اللحظي 🟢", ft.Colors.GREEN_400
                page.update()

                for a in sel:
                    await ws.send(f'42["instruments/update",{{"asset":"{a}","period":60}}]')
                    await ws.send(f'42["history/load",{{"asset":"{a}","index":{int(time.time())},"time":{int(time.time())},"offset":3600,"period":60}}]')

                while running:
                    now = datetime.now()
                    timer_txt.value = f"⏱️ {now.strftime('%H:%M:%S')} | متبقي للشمعة: {60 - now.second}ث"
                    page.update()

                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=0.5)
                        if msg == "2": await ws.send("3")
                        elif msg.startswith("42"):
                            data = json.loads(msg[2:])
                            if data[0] == "history/load" and "candles" in data[1]:
                                asset_name = data[1]["asset"]
                                candles_data[asset_name] = [{"o": x[1], "c": x[2], "h": x[3], "l": x[4]} for x in data[1]["candles"]]
                            elif data[0] == "quotes/stream":
                                q = data[1][0]
                                a_name, price = q[0], q[2]
                                if a_name in candles_data and candles_data[a_name]:
                                    candles_data[a_name][-1]["c"] = price
                                    candles_data[a_name][-1]["h"] = max(candles_data[a_name][-1]["h"], price)
                                    candles_data[a_name][-1]["l"] = min(candles_data[a_name][-1]["l"], price)
                    except asyncio.TimeoutError:
                        pass

                    if 40 <= now.second <= 42 and now.minute != last_m:
                        last_m = now.minute
                        best, top = None, 0
                        for a in sel:
                            await ws.send(f'42["history/load",{{"asset":"{a}","index":{int(time.time())},"time":{int(time.time())},"offset":3600,"period":60}}]')
                            if a in candles_data and len(candles_data[a]) >= 55:
                                d, s, ms, cn, r = analyze(candles_data[a])
                                if d in ["CALL", "PUT"] and s >= req and s > top:
                                    top, best = s, (a, d, s, ms, cn, r)
                        if best:
                            a, d, s, ms, cn, r = best
                            card.bgcolor = ft.Colors.GREEN_900 if d == "CALL" else ft.Colors.RED_900
                            card.content = ft.Column([
                                ft.Text(f"{'🟢 صعود CALL' if d == 'CALL' else '🔴 هبوط PUT'} | {a} ({s}%)", size=18, weight="bold"),
                                ft.Text(f"🕯️ {cn} | 🧭 {ms}", size=13, color=ft.Colors.CYAN_200),
                                ft.Text(f"✅ {' • '.join(r)}", size=11),
                                ft.Text(f"⚡ ادخل مع بداية الشمعة القادمة (بعد {60 - now.second}ث)!", size=12, color=ft.Colors.AMBER_300)
                            ], spacing=3)
                            history.insert(0, f"[{now.strftime('%H:%M')}] {a} -> {d} ({s}%)")
                            if len(history) > 5: history.pop()
                            hist_col.controls = [ft.Text(i, size=12) for i in history]
                            page.update()
        except Exception as ex:
            running = False
            btn.text, btn.bgcolor = "🚀 تشغيل السكانر", ft.Colors.CYAN_700
            status_txt.value, status_txt.color = f"❌ خطأ: {str(ex)[:45]}", ft.Colors.RED_400
            page.update()

    def toggle(e):
        nonlocal running
        if not running:
            if not ssid_in.value:
                status_txt.value = "⚠️ أدخل رمز الجلسة (SSID) أولاً!"; page.update(); return
            running = True
            btn.text, btn.bgcolor = "🛑 إيقاف السكانر", ft.Colors.RED_700
            status_txt.value = "⏳ جاري الاتصال..."; page.update()
            page.run_task(ws_scanner)
        else:
            running = False
            btn.text, btn.bgcolor = "🚀 تشغيل السكانر", ft.Colors.CYAN_700
            status_txt.value, status_txt.color = "الحالة: متوقف ⏸️", ft.Colors.AMBER_400
            page.update()

    btn = ft.ElevatedButton("🚀 تشغيل السكانر", on_click=toggle, bgcolor=ft.Colors.CYAN_700, color=ft.Colors.WHITE, height=48, width=float("inf"))
    page.add(ft.Text("⚡ Quotex Pro Scanner M1", size=22, weight="bold", color=ft.Colors.CYAN_400), ssid_in, min_score, filter_sw, ft.Row(cbs, wrap=True), btn, status_txt, timer_txt, card, ft.Text("📜 آخر الإشارات:", weight="bold"), hist_col)

ft.run(main)
