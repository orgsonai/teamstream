from dataclasses import dataclass
import re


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
            raise ValueError("回答を1〜8000バイトで入力してください")
        if self.options and re.fullmatch(r"[0-9]+(?:[,\s]+[0-9]+)*", text):
            numbers = list(dict.fromkeys(int(value) for value in re.split(r"[,\s]+", text)))
            if any(not 1 <= value <= len(self.options) for value in numbers):
                raise ValueError("表示されている選択肢の番号を入力してください")
            if not self.multi and len(numbers) != 1:
                raise ValueError("この質問は選択肢を1つだけ選べます")
            return [self.options[value - 1][0] for value in numbers]
        return [text]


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
