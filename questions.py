from dataclasses import dataclass
import re

from i18n import tr


QUESTION_MARKER = re.compile(r"^ {0,3}\[\[question:[ \t]*(.+?)\]\][ \t]*$")
QUESTION_SECTION = re.compile(
    r"^ {0,3}(?:#{1,6}[ \t]+)?(?:\*\*)?"
    r"(?:決めてほしいこと|判断してほしいこと|確認したいこと|利用者への質問|ユーザーへの質問|質問(?:事項)?|(?:Open )?Questions|"
    r"待确认(?:事项|问题)?|需要(?:您|你|用户)(?:决定|确认)的(?:事项|问题)|[给向](?:您|你|用户)的(?:问题|提问))"
    r"(?=$|[ \t:：()（）*])", re.IGNORECASE,
)
QUESTION_ITEM = re.compile(r"^ {0,3}(?:[0-9]{1,2}[.)]|[-+*])[ \t]+(\S.*)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,}|'{3,})(.*)$")
DIRECT_QUESTION = re.compile(r"(?:どちら|どれ|いずれ|ご希望|よいですか|いいですか|よろしいですか|しますか|でしょうか|"
                             r"\b(?:which|should I|shall I|would you|do you want|may I|can I)\b|"
                             r"哪[个种一些]|是否|要不要|需不需要|可以吗|好吗|您希望|你希望)", re.IGNORECASE)


def text_questions(text):
    markers, items = [], []
    fence = ""
    last = ""
    in_section = False
    continuing = False
    for line in text.splitlines():
        marker = FENCE.match(line)
        if marker:
            delimiter, suffix = marker.groups()
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not suffix.strip():
                fence = ""
            in_section = continuing = False
            continue
        if fence:
            continue
        if line.strip():
            last = line.strip()
        if question := QUESTION_MARKER.fullmatch(line):
            markers.append(question[1].strip())
        elif QUESTION_SECTION.match(line):
            items.clear()
            in_section = True
            continuing = False
        elif in_section:
            if item := QUESTION_ITEM.match(line):
                items.append(item[1].strip())
                continuing = True
            elif not line.strip():
                continuing = False
            elif continuing and not line.lstrip().startswith("#"):
                items[-1] += " " + line.strip()
            else:
                in_section = False
    if not markers and not items and not fence and last.endswith(("?", "？")) and DIRECT_QUESTION.search(last):
        items.append(last)
    questions = dict.fromkeys(question for question in (markers or items) if question)
    return tuple(Question(str(i), question, ()) for i, question in enumerate(questions, 1))


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    options: tuple[tuple[str, str], ...]
    multi: bool = False
    secret: bool = False

    def answer(self, text):
        text = text.strip()
        if not text or len(text.encode("utf-8")) > 8_000:
            raise ValueError(tr("回答を1〜8000バイトで入力してください"))
        if self.options and re.fullmatch(r"[0-9]+(?:[,\s]+[0-9]+)*", text):
            numbers = list(dict.fromkeys(int(value) for value in re.split(r"[,\s]+", text)))
            if any(not 1 <= value <= len(self.options) for value in numbers):
                raise ValueError(tr("表示されている選択肢の番号を入力してください"))
            if not self.multi and len(numbers) != 1:
                raise ValueError(tr("この質問は選択肢を1つだけ選べます"))
            return [self.options[value - 1][0] for value in numbers]
        return [text]


class QuestionPicker:
    def __init__(self, question):
        self.question = question
        self.focus = 0
        self.checked = set()
        self.editing = question.secret or not question.options

    def move(self, step):
        self.focus = (self.focus + step) % (len(self.question.options) + 1)

    def shortcut(self, key):
        if not (len(key) == 1 and key in "123456789" and int(key) <= len(self.question.options)):
            return False
        self.focus = int(key) - 1
        if self.question.multi:
            self.toggle()
        return True

    def toggle(self):
        if self.focus < len(self.question.options):
            self.checked.symmetric_difference_update({self.focus})

    def answer(self):
        if self.focus == len(self.question.options):
            self.editing = True
            return None
        if self.question.multi and not self.checked:
            raise ValueError(tr("Space または番号で選択してください"))
        selected = sorted(self.checked) if self.question.multi else [self.focus]
        return ",".join(str(index + 1) for index in selected)


def parse_questions(items, key_field):
    if not isinstance(items, list):
        return ()
    questions = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key, text = item.get(key_field), item.get("question")
        if not isinstance(key, str) or not key or not isinstance(text, str) or not text.strip():
            continue
        options = tuple(
            (option["label"], option.get("description", ""))
            for option in item.get("options") or []
            if isinstance(option, dict) and isinstance(option.get("label"), str)
        )
        questions.append(Question(key, text, options, item.get("multiSelect") is True,
                                  item.get("isSecret") is True))
    if len({question.key for question in questions}) != len(questions):
        return ()
    return tuple(questions)
