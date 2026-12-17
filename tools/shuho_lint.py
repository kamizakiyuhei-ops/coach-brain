#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
shuho_lint.py — 週報の数値を機械的に読み取り、誤読を構造的に防ぐゲート。

背景：
  references/マインドカルテ_傾向リストと日報仕様.md §3
  で
  定めた恒久ルールが、ドキュメントを読まなかったセッションで守られず、
  過去に実際の週報で誤読事故が発生している（回帰テストとして下記に固定）。
  「読む前提のルール」は読み忘れで破れるため、数値の側からゲートをかける。

使い方：
  python3 shuho_lint.py --report 週報.txt [--prev 前回週報.txt] [--draft 文案.txt]
  python3 shuho_lint.py --report - < 週報.txt      # 標準入力
  python3 shuho_lint.py --selftest                 # 内蔵テストを実行

出力：
  数値読み取り表（各数値を 未来／過去／累積 に分類）
  + そのまま使える安全な言い換え
  + BLOCK（この文案は出してはいけない）／WARN（要確認）／OK
終了コード：
  0 = OK / 1 = WARN あり / 2 = BLOCK あり
"""

import argparse
import re
import sys
import unicodedata
from datetime import date, datetime

RULE_SRC = "references/マインドカルテ_傾向リストと日報仕様.md §3 ／ inbox/dif_20260727_shuho_format_rule.md"

# 行動実績で「予定／実施／累計」の3点セットを持つ指標
FLOW_METRICS = ["電話", "1回目デート", "2回目デート", "3回目デート"]
# クロージング行だけ形式が違う（実施数・成功数、成功数は累積）
CL_METRIC = "クロージング"

# 文案に出てはいけない表現（予定と実施を結びつける達成率フレーム）
FORBIDDEN_PATTERNS = [
    (r"達成率", "予定と実施を結びつけた達成率評価"),
    (r"予定\s*(通り|どおり)", "予定と実施を結びつけた達成率評価"),
    (r"予定\s*[0-9０-９]*\s*件?\s*に対(し|して)", "予定と実施を結びつけた達成率評価"),
    (r"(予定|組んだ).{0,30}(飛んで|飛んだ|流れて|流れた|消えた|消えて)", "予定を未達として詰める表現"),
    (r"予定.{0,20}(未達|下回)", "予定と実施を結びつけた未達評価"),
    (r"(実施|実績).{0,20}(予定).{0,20}(下回|届いて)", "予定と実施を結びつけた未達評価"),
    (r"やり切", "予定を計画とみなした達成表現（予定＝未来のため成立しない）"),
]


def z2h(s: str) -> str:
    """全角英数字・記号を半角へ寄せる。"""
    return unicodedata.normalize("NFKC", s)


def parse_report(text: str) -> dict:
    """週報テキストから行動実績とメタ情報を抽出する。"""
    t = z2h(text)
    lines = [ln.strip() for ln in t.splitlines()]
    result = {"flow": {}, "cl": {}, "meta": {}}

    def find_num(label_variants, start, stop):
        """start行以降 stop行未満から label: 数値 を拾う。"""
        for i in range(start, min(stop, len(lines))):
            for lab in label_variants:
                m = re.match(rf"^{lab}\s*[:：]?\s*([0-9]+)\s*$", lines[i])
                if m:
                    return int(m.group(1)), i
        return None, None

    # フロー指標：見出し行の直後 6 行以内に予定/実施/累計 を探す
    for i, ln in enumerate(lines):
        name = ln.rstrip("：:").strip()
        if name in FLOW_METRICS:
            plan, _ = find_num(["予定"], i + 1, i + 7)
            done, _ = find_num(["実施", "実施数"], i + 1, i + 7)
            total, _ = find_num(["累計", "合計"], i + 1, i + 7)
            if plan is not None or done is not None:
                result["flow"][name] = {"予定": plan, "実施": done, "累計": total}
        elif name == CL_METRIC:
            done, _ = find_num(["実施数", "実施"], i + 1, i + 7)
            ok, _ = find_num(["成功数", "成功"], i + 1, i + 7)
            if done is not None or ok is not None:
                result["cl"] = {"実施数": done, "成功数": ok}

    # 課金終了予定日 / 部門終了予定日
    m = re.search(r"(マッチングアプリ)?課金終了予定日\s*[:：]?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", t)
    if m:
        result["meta"]["課金終了予定日"] = date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
    m = re.search(r"音声添削提出回数\s*[:：]?\s*(\d+)", t)
    if m:
        result["meta"]["音声添削提出回数"] = int(m.group(1))
    return result


def build_report(cur: dict, prev: dict | None, today: date, raw: str = "") -> tuple[list, list, list]:
    """(表の行, 安全な言い換え, 指摘) を返す。"""
    rows, phrases, findings = [], [], []

    # 解析漏れの検知：数値項目らしき語があるのに1件も取れていない＝黙って素通しする最悪ケース
    if raw and not cur["flow"] and not cur["cl"]:
        if re.search(r"(予定|実施数|実施|成功数|累計)\s*[^\S\n]*[:：=\-–—]?[^\S\n]*[0-9]", z2h(raw)):
            findings.append(("BLOCK", "行動実績らしき数値があるのに1件も解析できていない＝フォーマットが想定外。"
                                      "このツールの出力を信用せず、§3のルールを手で当てるか、パーサを直すこと"))

    for name in FLOW_METRICS:
        if name not in cur["flow"]:
            continue
        v = cur["flow"][name]
        plan, done, total = v["予定"], v["実施"], v["累計"]
        if done is not None:
            rows.append((name, "実施", done, "過去＝直近1週間の実績", "先週の成果としてのみ評価する"))
        if plan is not None:
            rows.append((name, "予定", plan, "未来＝今週これから", "先の予定が押さえられている兆候として別枠で評価する"))
        if total is not None:
            rows.append((name, "累計", total, "累積＝受講開始からの通算", "週次の成果として語らない"))

        if done is not None:
            phrases.append(f"{name}は先週{done}件実施。")
        if plan is not None and plan > 0:
            phrases.append(f"{name}は今週すでに{plan}件押さえられている。")
        if plan == 0 and done is not None:
            findings.append(("WARN", f"{name}の今週の予定が0件。母数が途切れる可能性があるので、そこだけ確認を投げる"))

        # 前回との比較は「実施」同士でのみ行う
        if prev and name in prev["flow"]:
            pdone = prev["flow"][name]["実施"]
            if pdone is not None and done is not None:
                if done < pdone:
                    findings.append(("INFO", f"{name}の実施が前回{pdone}件→今回{done}件。実施同士の比較なので、ここは指摘してよい"))
                elif done > pdone:
                    findings.append(("INFO", f"{name}の実施が前回{pdone}件→今回{done}件と増加。認定材料"))

    if cur["cl"]:
        done, ok = cur["cl"].get("実施数"), cur["cl"].get("成功数")
        if done is not None:
            rows.append((CL_METRIC, "実施数", done, "累積の可能性が高い（週次と明示されていない）", "前回値と照合するまで週次成果として語らない"))
        if ok is not None:
            rows.append((CL_METRIC, "成功数", ok, "累積＝受講開始からの通算（確定ルール）", "前回値と一致するなら今週の新規成功はゼロ"))

        prev_ok = prev["cl"].get("成功数") if prev and prev.get("cl") else None
        if ok is None:
            pass
        elif prev_ok is None:
            findings.append(("BLOCK", f"クロージング成功数{ok}は累積値。前回週報の成功数が未取得のため、"
                                      f"今週の新規成功が何件かを判定できない。成功率・達成の祝辞を書くことは禁止。"
                                      f"前回週報を渡すか、講師に確認すること"))
        elif ok == prev_ok:
            findings.append(("BLOCK", f"クロージング成功数が前回と同じ{ok}＝今週の新規成功はゼロ。"
                                      f"成功したかのような祝辞を書かないこと（実施数の増加は挑戦があった事実のみを示す）"))
        else:
            findings.append(("INFO", f"クロージング成功数が前回{prev_ok}→今回{ok}＝今週の新規成功{ok - prev_ok}件。認定してよい"))

    # 課金終了予定日
    d = cur["meta"].get("課金終了予定日")
    if d:
        if d < today:
            findings.append(("BLOCK", f"マッチングアプリ課金終了予定日{d}が本日{today}時点で経過済み。"
                                      f"母数が物理的に止まっている可能性があるため、行動量の指摘より先に稼働状況の確認を投げること"))
        elif (d - today).days <= 7:
            findings.append(("WARN", f"マッチングアプリ課金終了予定日{d}まで残り{(d - today).days}日。継続の意思確認を添える"))

    return rows, phrases, findings


def lint_draft(draft: str) -> list:
    """文案に禁止表現が含まれていないか検査する。"""
    out = []
    t = z2h(draft)
    for pat, why in FORBIDDEN_PATTERNS:
        for m in re.finditer(pat, t):
            s = max(0, m.start() - 25)
            e = min(len(t), m.end() + 25)
            snippet = t[s:e].replace("\n", " ")
            out.append(("BLOCK", f"禁止表現「{m.group(0)}」＝{why}／該当箇所: …{snippet}…"))
    return out


def render(rows, phrases, findings) -> str:
    buf = []
    buf.append("=== 数値読み取り表（この表を講師への回答に必ず貼る） ===")
    if rows:
        buf.append(f"{'指標':<12}{'項目':<7}{'値':>4}  {'区分':<34}{'扱い方'}")
        for name, key, val, kind, how in rows:
            buf.append(f"{name:<12}{key:<7}{val:>4}  {kind:<34}{how}")
    else:
        buf.append("（行動実績の数値は検出されませんでした）")

    buf.append("")
    buf.append("=== そのまま使える安全な言い換え ===")
    buf.extend(f"- {p}" for p in phrases) if phrases else buf.append("（なし）")

    buf.append("")
    buf.append("=== 判定 ===")
    if not findings:
        buf.append("OK — ブロック事項なし")
    for level, msg in sorted(findings, key=lambda x: {"BLOCK": 0, "WARN": 1, "INFO": 2}[x[0]]):
        buf.append(f"[{level}] {msg}")

    buf.append("")
    buf.append(f"根拠: {RULE_SRC}")
    return "\n".join(buf)


SELFTESTS = []


def selftest() -> int:
    """内蔵テスト。実データと過去の失敗ケースで挙動を固定する。"""
    failures = []

    def check(label, cond, detail=""):
        if cond:
            print(f"  PASS  {label}")
        else:
            print(f"  FAIL  {label} {detail}")
            failures.append(label)

    print("--- test1: 実事故ケースA（予定と実施の混同） ---")
    t1 = """▼行動実績
電話
予定：2
実施：2
累計：13

1回目デート
予定：4
実施：1
累計：28

2回目デート
予定：0
実施：2
累計：10

クロージング
実施数：8
成功数：7

▼マッチングアプリ課金終了予定日
2026年9月29日
"""
    c1 = parse_report(t1)
    check("1回目デートを 予定4/実施1/累計28 で解析", c1["flow"]["1回目デート"] == {"予定": 4, "実施": 1, "累計": 28}, c1["flow"].get("1回目デート"))
    check("クロージングを 実施8/成功7 で解析", c1["cl"] == {"実施数": 8, "成功数": 7}, c1["cl"])
    check("課金終了日を解析", c1["meta"].get("課金終了予定日") == date(2026, 9, 29))
    rows1, ph1, f1 = build_report(c1, None, date(2026, 9, 7))
    kinds = {(n, k): kind for n, k, v, kind, how in rows1}
    check("実施が『過去』に分類される", "過去" in kinds[("1回目デート", "実施")])
    check("予定が『未来』に分類される", "未来" in kinds[("1回目デート", "予定")])
    check("前回値なしで成功数の祝辞をBLOCKする", any(l == "BLOCK" and "累積値" in m for l, m in f1))
    check("2回目デート予定0をWARNで拾う", any(l == "WARN" and "2回目デート" in m for l, m in f1))
    check("安全な言い換えに達成率表現が出ない", not any("達成" in p or "やり切" in p for p in ph1))

    print("--- test2: 今回実際に書いてしまった誤り文案を検出できるか ---")
    bad = "1回目デート、予定4件に対して実施1件。3件飛んでいます。その3件が何で消えたのかを書いてください。"
    d2 = lint_draft(bad)
    check("『予定4件に対して実施1件』をBLOCK", any("に対" in m for l, m in d2), d2)
    check("『飛んでいます』をBLOCK", any("飛んで" in m for l, m in d2), d2)

    print("--- test3: 実事故ケースB（予定2/実施2をやり切ったと書いた） ---")
    bad3 = "電話、予定2件および実施2件でしっかり達成できてますね！予定通りやり切れています。"
    d3 = lint_draft(bad3)
    check("『予定通り』をBLOCK", any("予定通り" in m or "予定どおり" in m for l, m in d3), d3)
    check("『やり切』をBLOCK", any("やり切" in m for l, m in d3), d3)

    print("--- test4: 実事故ケースC（成功数の据え置きを祝辞にした） ---")
    prev4 = "クロージング\n実施数：1\n成功数：1\n"
    cur4 = "クロージング\n実施数：2\n成功数：1\n"
    _, _, f4 = build_report(parse_report(cur4), parse_report(prev4), date(2026, 7, 27))
    check("成功数据え置きで新規成功ゼロをBLOCK", any(l == "BLOCK" and "新規成功はゼロ" in m for l, m in f4), f4)
    prev4b = "クロージング\n実施数：1\n成功数：1\n"
    cur4b = "クロージング\n実施数：3\n成功数：2\n"
    _, _, f4b = build_report(parse_report(cur4b), parse_report(prev4b), date(2026, 7, 27))
    check("成功数が増えたら認定INFOを出す", any(l == "INFO" and "新規成功1件" in m for l, m in f4b), f4b)

    print("--- test5: 課金切れケース ---")
    t5 = "▼マッチングアプリ課金終了予定日\n2026年9月2日\n"
    _, _, f5 = build_report(parse_report(t5), None, date(2026, 9, 7))
    check("課金終了日の経過をBLOCK", any(l == "BLOCK" and "経過済み" in m for l, m in f5), f5)
    _, _, f5b = build_report(parse_report("▼マッチングアプリ課金終了予定日\n2026年9月10日\n"), None, date(2026, 9, 7))
    check("残り7日以内をWARN", any(l == "WARN" and "残り" in m for l, m in f5b), f5b)

    print("--- test6: 表記ゆれ（全角数字・スペース・コロン無し） ---")
    t6 = "電話\n予定 ： ２\n実施：２\n累計 : １３\n"
    c6 = parse_report(t6)
    check("全角数字・空白ゆれを吸収", c6["flow"]["電話"] == {"予定": 2, "実施": 2, "累計": 13}, c6["flow"])

    print("--- test7: 正常系（誤解を招く数値がない文案は素通しする） ---")
    good = "1回目デートは先週1件実施でしたね。今週は4件押さえられているので、そこは必ず実施まで持っていきましょう。"
    check("正しい文案はBLOCKしない", lint_draft(good) == [], lint_draft(good))

    print("--- test8: 実施同士の比較は許可される ---")
    prev8 = "1回目デート\n予定：2\n実施：5\n累計：27\n"
    cur8 = "1回目デート\n予定：4\n実施：1\n累計：28\n"
    _, _, f8 = build_report(parse_report(cur8), parse_report(prev8), date(2026, 9, 7))
    check("実施の前回比較をINFOで出す", any(l == "INFO" and "実施が前回5件→今回1件" in m for l, m in f8), f8)

    print("--- test9: 想定外フォーマットで黙って素通ししないか ---")
    weird = "▼行動実績\nテレアポ\n予定=4\n実施=1\n"
    c9 = parse_report(weird)
    _, _, f9 = build_report(c9, None, date(2026, 9, 7), weird)
    check("解析ゼロ件をBLOCKする", any(l == "BLOCK" and "解析できていない" in m for l, m in f9), f9)
    plain = "▼先週のできたこと\n・電話デート1回\n・1回目デート2回\n"
    c9b = parse_report(plain)
    _, _, f9b = build_report(c9b, None, date(2026, 9, 7), plain)
    check("数値項目がない週報は素通しする（誤検知なし）", not any(l == "BLOCK" for l, m in f9b), f9b)

    print("--- test10: 見出しに紛れる語で誤検出しないか ---")
    noise = "▼受講開始後の初回デート回数\n5回以上\n\n電話\n予定：2\n実施：2\n累計：13\n"
    c10 = parse_report(noise)
    check("電話だけを拾い、他を巻き込まない", set(c10["flow"]) == {"電話"} and c10["flow"]["電話"]["実施"] == 2, c10["flow"])

    print()
    if failures:
        print(f"RESULT: FAILED ({len(failures)}件) -> {failures}")
        return 1
    print("RESULT: ALL PASS")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="今回の週報テキストのパス（- で標準入力）")
    ap.add_argument("--prev", help="前回の週報テキストのパス（クロージング成功数の照合に使う）")
    ap.add_argument("--draft", help="返信文案のパス（禁止表現を検査）")
    ap.add_argument("--today", help="YYYY-MM-DD（省略時は実行日）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        sys.exit(selftest())

    if not a.report and not a.draft:
        ap.error("--report か --draft のどちらかは必須です")

    today = datetime.strptime(a.today, "%Y-%m-%d").date() if a.today else date.today()
    findings = []

    if a.report:
        text = sys.stdin.read() if a.report == "-" else open(a.report, encoding="utf-8").read()
        cur = parse_report(text)
        prev = parse_report(open(a.prev, encoding="utf-8").read()) if a.prev else None
        rows, phrases, f = build_report(cur, prev, today, text)
        findings += f
        print(render(rows, phrases, f))

    if a.draft:
        d = lint_draft(open(a.draft, encoding="utf-8").read())
        findings += d
        print()
        print("=== 文案の禁止表現チェック ===")
        print("OK — 禁止表現なし" if not d else "\n".join(f"[{l}] {m}" for l, m in d))

    levels = {l for l, _ in findings}
    sys.exit(2 if "BLOCK" in levels else (1 if "WARN" in levels else 0))


if __name__ == "__main__":
    main()
