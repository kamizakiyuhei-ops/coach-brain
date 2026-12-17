#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
voice_lint.py — 生徒向け文案の文体ゲート（coach-brain v1.0）

使い方:
    python3 tools/voice_lint.py <文案ファイル>
    python3 tools/voice_lint.py <文案ファイル> --context <生徒文脈ファイル>
    python3 tools/voice_lint.py --selftest

終了コード: 0 = クリーン / 1 = 違反あり

【このツールの目的】
文書に書いたルールは読み忘れで破られる。決定的に防げるのは生成後の機械検査だけ。
**実行結果の行を講師への回答に必ず貼ること。** 貼っていなければ検査を通して
いないことが講師側から一目で分かる——この可視化が防止策の本体。

【育て方】
PATTERNS に1行足すだけで検査項目が増える。あなたがAIの文案を手直ししたら、
その表現を PATTERNS に追加し、VOICE.md の手直しパターンにも記録する（セットで運用）。
配布時点では「どの講師にも共通して有害なもの」だけが入っている。
"""

import argparse
import re
import sys

# ---------------------------------------------------------------------------
# 検査パターン
#   (正規表現, レベル, メッセージ)
#   レベル: ERROR = 直すまで提示禁止 / WARN = 確認推奨
#
#   ★あなた専用の禁止表現はここに足していく（例: 自分が毎回直している語尾）
# ---------------------------------------------------------------------------
PATTERNS = [
    # --- 敬語の崩れ（生徒へのLINEは必ず敬語） ---
    (r"(だよね|だよ|じゃん|しようぜ|かな\？|してね)(?![」』])", "ERROR",
     "生徒へのLINEは必ず敬語。タメ口が混入している"
     "（※デート会話の例文としてカギカッコ内に書く場合は除外される）"),

    # --- AIが書きがちな定型・作業感覚由来の語 ---
    (r"承知(いた)?しました", "WARN", "AI的な定型。生徒向けの自然な言い回しに変換する"),
    (r"以下の(とおり|通り)(です|になります)", "WARN", "文書的すぎる。LINEの口語に直す"),
    (r"(まず|次に|最後に)第[一二三]に", "WARN", "論文調。LINEの流れに直す"),
    (r"上記(の|を)", "WARN", "LINEで「上記」は不自然。指示語か具体名に直す"),
    (r"^\s*#{1,6}\s", "WARN", "Markdownの見出しはLINEに貼れない"),
    (r"\*\*[^*]+\*\*", "ERROR",
     "Markdownの太字はLINEでそのまま記号として表示される。"
     "強調は単独行化＋「！」、または「\"」括りにする"),

    # --- 内部語彙の漏れ（分析ラベルを生徒向け本文に出さない） ---
    (r"(完璧主義|自己否定|自慢・自己正当化|自分が出せない|キャパオーバー)傾向", "ERROR",
     "傾向5型のラベル名をそのまま生徒に出さない（外在化した平易な言葉に変換する）"),
    (r"壁[①②③④⑤⑥⑦]", "ERROR", "内部の分類記号を生徒向け本文に出さない"),
    (r"(セグメント|ペルソナ|プロファイリング|カルテ)", "ERROR",
     "内部の分類語を生徒向け本文に出さない"),

    # --- 内容の恒久ルール ---
    (r"脈(あり|なし|が(ある|ない))", "ERROR",
     "脈フレーミングの全面禁止【S】。安心材料は行動ベースの事実か理論的フレームで示す"),
    (r"達成率", "ERROR",
     "週報の「予定」と「実施」は別の数字。達成率フレームでの評価は禁止"),
]

# 内部文脈の漏れを検出する対比構文（--context と併用して精度が上がる）
CONTRAST_PATTERNS = [
    r"[^\n。]{2,30}ではなく",
    r"[^\n。]{2,30}以前の(話|問題)",
    r"[^\n。]{2,30}では終わら(ず|ない)",
    r"[^\n。]{2,30}というより",
    r"[^\n。]{2,30}ではありません",
]

# タメ口判定から除外する行（デート会話の例文は必ずタメ口で書くため）
QUOTE_LINE = re.compile(r"[「『].*[」』]")


def lint(text, context=None):
    errors, warns = [], []
    for i, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if not stripped:
            continue
        for pat, level, msg in PATTERNS:
            # 例文（カギカッコ内）はタメ口チェックの対象外
            if "敬語" in msg and QUOTE_LINE.search(stripped):
                continue
            if re.search(pat, stripped):
                item = (i, stripped[:60], msg)
                (errors if level == "ERROR" else warns).append(item)

    # 内部文脈の漏れ検査
    for i, line in enumerate(text.split("\n"), 1):
        for pat in CONTRAST_PATTERNS:
            m = re.search(pat, line)
            if not m:
                continue
            target = m.group(0)
            if context is None:
                warns.append((i, target[:60],
                              "否定・対比構文。否定している対象が生徒の文脈に実在するか確認せよ"
                              "（--context を渡すと機械照合できる）"))
            else:
                # 否定対象の語が生徒側文脈に実在するか
                key = re.sub(r"(ではなく|以前の(話|問題)|では終わら(ず|ない)|というより|ではありません)$",
                             "", target).strip()
                if key and key not in context:
                    errors.append((i, target[:60],
                                   "否定している対象が生徒の文脈に実在しない＝講師とAIのやり取りが"
                                   "本文に漏れている可能性が高い。削除するか表現を変える"))
    return errors, warns


def report(errors, warns):
    for i, frag, msg in errors:
        print("ERROR L%d: %s\n        → %s" % (i, frag, msg))
    for i, frag, msg in warns:
        print("WARN  L%d: %s\n        → %s" % (i, frag, msg))
    if errors:
        print("NG: ERROR %d件 / WARN %d件 ——直すまで提示しないこと" % (len(errors), len(warns)))
        return 1
    print("OK: 違反なし（WARN %d件）" % len(warns))
    return 0


SELFTESTS = [
    ("週報の達成率が高くて素晴らしいです！", 1, "達成率フレームを検出できる"),
    ("脈ありだと思いますよ！", 1, "脈フレーミングを検出できる"),
    ("**ここが重要です**", 1, "Markdown太字を検出できる"),
    ("完璧主義傾向が出ていますね", 1, "内部ラベルの漏れを検出できる"),
    ("次のデートまでに1つだけ試してみましょう！", 0, "正常な文案は通る"),
    ("例えば「今度どっか行こうよ」って聞いてみてください！", 0,
     "カギカッコ内のタメ口例文は通る"),
]


def selftest():
    ng = 0
    for text, expect, desc in SELFTESTS:
        e, w = lint(text)
        got = 1 if e else 0
        ok = (got == expect)
        print("%s %s" % ("PASS" if ok else "FAIL", desc))
        if not ok:
            ng += 1
    print("selftest: %d/%d" % (len(SELFTESTS) - ng, len(SELFTESTS)))
    return 1 if ng else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", nargs="?", help="文案ファイル")
    ap.add_argument("--context", help="生徒の発言・実際に送った文面だけを入れたファイル"
                                      "（AIの分析メモは渡さない）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        sys.exit(selftest())
    if not a.draft:
        ap.error("文案ファイルを指定してください")

    with open(a.draft, encoding="utf-8") as f:
        text = f.read()
    context = None
    if a.context:
        with open(a.context, encoding="utf-8") as f:
            context = f.read()
    sys.exit(report(*lint(text, context)))


if __name__ == "__main__":
    main()
