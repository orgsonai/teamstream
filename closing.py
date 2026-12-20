"""Recognize a short request to stop, to wrap up or to resume, which must not start another round of planning and review."""
import re
import unicodedata


STOP = r"停止|中断|終了|ストップ|stop|(?:止|と)めて|(?:辞|や)めて|切り上げて?|停止|终止|中止|暂停|停下来?"
HANDOFF = r"引き?継ぎ?(?:書|ぎ|メモ|資料|事項)?|ひきつぎ|ハンドオフ|hand[ -]?(?:off|over)|wrap(?:ping)? (?:it )?up|交接|收尾"
SHIP = r"git|コミット|commit|プッシュ|push|main|提交|推送"
RESUME = r"再開|続けて|続き|resume|continue|go on|继续|恢复"
# "When the current work is done": the work in progress ends first, and only then the wrap-up starts.
LATER = (r"(?:今の|いまの|この|その)?(?:作業|仕事|それ|これ)?(?:が|を)?(?:終わ(?:ったら|り次第|れば)|区切り(?:で|がついたら|が付いたら)?|済んだら)|"
         r"\b(?:after|when|once)\b(?: (?:the|this|your|you're|you are|current|work|is|are|done|finished|finish(?:ed)?))*|"
         r"(?:当前|现在)?(?:的)?(?:工作|任务)?(?:做完|完成|结束)(?:后|之后|以后)")
FILLER = (r"一旦|いったん|一度|ひとまず|とりあえず|今日は|今回は|ここまで|もう|今すぐ|すぐ|即時|即|だから|それでは|では|じゃあ|はい|"
          r"作業|全部|全て|すべて|全員|まで|だけ|して|したい|する|やって|行って|残して|作って|作成|書いて|更新|から|その後|あと|"
          r"お願い|おねがい|いたします|致します|します|です|下さい|ください|ほしい|欲しい|よろしく|って|[をはがでにともの、。,.!・~ー\s]|"
          r"\b(?:please|now|for|and|then|the|all|everything|everyone|it|this|work|changes|to|here|today|just)\b|"
          r"请|先|一下|全部|全体|所有|工作|任务|更改|代码|并且?|然后|再|和|后|现在|立即|马上|今天|到此为止|吧|了|把")
WORDS = re.compile(f"(?:{LATER}|{STOP}|{HANDOFF}|{SHIP}|{FILLER})+")
RESUMING = re.compile(f"(?:{RESUME}|{FILLER})+")
MAX_LENGTH = 60


def closing_request(text):
    """Return "stop", "handoff", "ship" or "resume" when the text asks for nothing else, otherwise None.

    Every word has to be known. "終了処理を実装して" or "終了したら教えて" is ordinary work.
    """
    text = unicodedata.normalize("NFKC", text).strip().lower()
    if not text or len(text) > MAX_LENGTH:
        return None
    if RESUMING.fullmatch(text) and re.search(RESUME, text):
        return "resume"
    if not WORDS.fullmatch(text):
        return None
    # "Work until the end" is the opposite of a request to stop.
    if re.search(f"(?:{STOP})まで", text):
        return None
    if re.search(HANDOFF, text):
        return "handoff"
    stops, ships = re.search(STOP, text), re.search(r"コミット|commit|プッシュ|push|提交|推送", text)
    if stops:
        return "handoff" if ships else "stop"
    return "ship" if ships else None


def after_current(text):
    """Whether a request to wrap up waits until the work in progress is done, as in "区切りで引き継ぎして"."""
    return bool(re.search(LATER, unicodedata.normalize("NFKC", text).strip().lower()))
