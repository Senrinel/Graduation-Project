"""
韓文斷詞：把 Okt、Komoran、Kkma（KoNLPy）與 Mecab-ko 包成同一個介面。

字典收錄的是辭典形（例如「좋다」），斷詞器輸出的動詞、形容詞是語幹（「좋」），
所以查字典前要還原：
- Okt 以 stem=True 直接輸出原形。
- Komoran、Kkma、Mecab-ko 輸出語幹，補上「다」。
- Mecab-ko 會把「語幹＋語尾」合併成一個詞（標記如 VV+EF），從 expression 欄位取出語幹。

各引擎的詞性標記系統不同，content_word() 把名詞、動詞、形容詞統一判斷為實詞。
"""

from __future__ import annotations

from typing import List, NamedTuple, Protocol


class Token(NamedTuple):
    word: str              # 斷詞輸出的文字
    pos: str               # 引擎原始詞性標記
    dictionary_form: str   # 查字典用的辭典形


class Tokenizer(Protocol):
    def tokenize(self, text: str) -> List[Token]:
        ...


_PREDICATE_TAGS = {
    "okt": {"Verb", "Adjective"},
    "komoran": {"VV", "VA", "VX"},
    "kkma": {"VV", "VA", "VXV", "VXA"},
    "mecab": {"VV", "VA", "VX"},
}

_CONTENT_TAGS = {
    "okt": {"Noun", "Verb", "Adjective", "Adverb"},
    "komoran": {"NNG", "NNP", "VV", "VA", "MAG"},
    "kkma": {"NNG", "NNP", "VV", "VA", "MAG"},
    "mecab": {"NNG", "NNP", "VV", "VA", "MAG"},
}


def content_word(engine_name: str, pos: str) -> bool:
    """是否為實詞（一般名詞、專有名詞、動詞、形容詞、一般副詞），與 Channel 2 的輸出範圍一致。"""
    return pos in _CONTENT_TAGS[engine_name]


def _to_dictionary_form(engine_name: str, word: str, pos: str) -> str:
    if pos in _PREDICATE_TAGS[engine_name] and not word.endswith("다"):
        return word + "다"
    return word


class _KonlpyTokenizer:
    def __init__(self, engine_name: str, tagger):
        self.engine_name = engine_name
        self._tagger = tagger

    def _pos(self, text: str):
        if self.engine_name == "okt":
            return self._tagger.pos(text, stem=True)
        return self._tagger.pos(text)

    def tokenize(self, text: str) -> List[Token]:
        return [
            Token(word=word, pos=pos, dictionary_form=_to_dictionary_form(self.engine_name, word, pos))
            for word, pos in self._pos(text)
        ]


class _MecabTokenizer:
    """使用 mecab-python3 + mecab-ko-dic；沒有時改用 konlpy.tag.Mecab。"""

    engine_name = "mecab"

    def __init__(self):
        self._native = None
        self._tagger = None
        try:
            import mecab_ko_dic
            import MeCab
            self._native = MeCab.Tagger(mecab_ko_dic.MECAB_ARGS)
            return
        except Exception:
            pass
        try:
            from konlpy.tag import Mecab as KonlpyMecab
            self._tagger = KonlpyMecab()
        except Exception as e:
            raise RuntimeError(
                "無法初始化 Mecab-ko。可執行 pip install mecab-python3 mecab-ko-dic 安裝。"
            ) from e

    def pos(self, text: str) -> List[tuple[str, str]]:
        if self._native is None:
            return self._tagger.pos(text)
        pairs = []
        node = self._native.parseToNode(text)
        while node:
            if node.surface:
                fields = node.feature.split(",")
                tag = fields[0]
                # 合併詞（例如 가요 → VV+EF）：expression 欄位為「가/VV/*+아요/EF/*」，取第一段的語幹
                if "+" in tag and len(fields) > 7 and fields[7] not in ("", "*"):
                    stem, stem_tag = fields[7].split("+")[0].split("/")[:2]
                    pairs.append((stem, stem_tag))
                else:
                    pairs.append((node.surface, tag))
            node = node.next
        return pairs

    def tokenize(self, text: str) -> List[Token]:
        return [
            Token(word=word, pos=pos, dictionary_form=_to_dictionary_form("mecab", word, pos))
            for word, pos in self.pos(text)
        ]


SUPPORTED_ENGINES = ("okt", "komoran", "kkma", "mecab")


def get_tokenizer(engine_name: str) -> Tokenizer:
    """依名稱建立斷詞器：okt、komoran、kkma、mecab。"""
    if engine_name == "okt":
        from konlpy.tag import Okt
        return _KonlpyTokenizer("okt", Okt())
    if engine_name == "komoran":
        from konlpy.tag import Komoran
        return _KonlpyTokenizer("komoran", Komoran())
    if engine_name == "kkma":
        from konlpy.tag import Kkma
        return _KonlpyTokenizer("kkma", Kkma())
    if engine_name == "mecab":
        return _MecabTokenizer()
    raise ValueError(f"不支援的斷詞引擎：{engine_name!r}（可用：{', '.join(SUPPORTED_ENGINES)}）")
